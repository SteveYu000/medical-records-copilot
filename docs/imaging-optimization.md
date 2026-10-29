# 影像识别接口优化与循证闭环实现说明

> 适用范围：`end-api/backend/app/modules/imaging`、`reasonableness`、`frontend` 影像相关交互。
> 关联文档：`docs/imaging.md`、`docs/reasonableness.md`。

## 1. 背景

改造前的影像链路可以概括为：

```text
前端选图 -> POST 原始二进制 -> 同步 httpx 调视觉模型 -> 整段文本塞进 findings
-> 前端把 text 拼进查房输入 -> 合理性审查只对 current_text 做正则
```

这条路能跑通，但存在两类问题：

1. **工程问题**：异步路由里跑同步 HTTP、原图直传、输出不可结构化、错误语义混乱、没有幂等和可复现元数据。
2. **循证问题**：影像记录与合理性审查完全脱节，审查无法判断“有没有影像、影像结论是否支持诊断”，也无法追溯模型输出来源。

本次改造的目标不是“再加一个读图按钮”，而是把影像变成一条**可验证、可追溯、可降级**的临床证据链。

## 2. 设计原则

改造按以下原则落地：

1. **模型输出只是候选证据**：`ImagingStudy` 默认是 `draft`，不是事实，也不是指南依据。
2. **医生确认才进入审查**：只有 `confirmed` 影像进入 `review_bundle`；`rejected` 永不进入。
3. **事实必须显式导入**：影像结论导入后是 `ClinicalFact(status=pending)`，仍需医生在事实核对中确认。
4. **可复现**：保存模型、提示词版本、请求 ID、原始 SHA256、尺寸、耗时、质量、原始输出摘要。
5. **输入最小化**：原始影像不出院区；只发送去 EXIF、缩放后的 JPEG，不保存原图。
6. **错误分层**：输入问题 422、体积问题 413、模型输出问题 502、服务问题 503，避免全部 503。
7. **降级透明**：模型不可用、质量不足、文本为空都显式标注，不把空结果当作正常。
8. **证据分层**：影像证据、已确认事实、指南依据、审查发现分开建模，不能混为一谈。

## 3. 新链路总览

```mermaid
flowchart LR
  A[前端选图 + 检查类型 + 临床补充] --> B[浏览器大小/类型预检]
  B --> C[POST /api/encounters/{id}/imaging]
  C --> D[Content-Length / 流式大小上限]
  D --> E[Pillow 解码 + 去 EXIF + 缩放 + JPEG]
  E --> F[SHA256 幂等检查]
  F -->|命中且非降级| G[返回既有 study]
  F -->|未命中| H[异步视觉模型 chat/completions]
  H --> I[JSON Schema 解析 + 错误分类]
  I --> J[ImagingStudy status=draft]
  J --> K[医生确认 confirmed / 拒绝 rejected]
  K --> L[review_bundle 进入合理性审查]
  L --> M[证据图 imaging 节点]
  K --> N[导入为待核对 ClinicalFact]
```

## 4. 关键改动与理由

### 4.1 异步调用，避免阻塞事件循环

**问题**：`router.analyze` 是 `async def`，但内部调用同步 `httpx.Client`。视觉模型单次可能几十秒，期间整个事件循环被占住，其他 API 也会被拖慢。

**做法**：

- `client.analyze` 改为 `async def`，使用 `httpx.AsyncClient`。
- 进程内按事件循环维护 `asyncio.Semaphore`，限制 `RADAR_MAX_CONCURRENCY`。
- 设置连接超时、总超时和有限重试；只对 429/5xx 做退避重试。
- 保留同步图像预处理（CPU 密集），但因为它发生在调用模型前，耗时可接受；后续如需要可再放入线程池。

**取舍**：没有做全局长连接单例，避免 TestClient/多事件循环下连接绑定问题；当前每次请求建一个 `AsyncClient`，但并发和阻塞问题已经解决。高并发场景可以进一步改为应用生命周期管理的连接池。

### 4.2 原图预处理与隐私边界

**问题**：64MB 原图直接 base64，会放大到约 85MB；EXIF 可能携带患者信息；DICOM 被当作普通图片发送必然失败。

**做法**：

- 先检查 `Content-Length`，再流式读取并硬上限。
- Pillow `Image.open` + `load` 验证真实图片，拒绝伪造扩展名。
- 拒绝 DICOM/NIfTI，提示先转成 PNG/JPEG 截图。
- `ImageOps.exif_transpose` 后重新编码，天然丢弃 EXIF。
- 最大边默认 2048，JPEG 质量 88；压缩后仍超限则继续降质/缩放。
- 只保存原始 SHA256、MIME、原始/压缩尺寸和字节数，不保存原图。

**取舍**：重编码会损失一部分原始像素信息，对 CT 窗宽窗位有影响。当前产品只接受图片截图，不处理 DICOM 序列；如果后续要读原始 DICOM，需要单独的 pydicom 窗宽窗位管线，不能复用这条“截图”链路。

### 4.3 结构化输出，拆分所见与印象

**问题**：旧实现把模型整段文本全部塞进 `findings`，`impression` 永远是空串；前端只能展示一段自由文本，审查也无法区分“观察”与“结论”。

**做法**：

- 提示词要求固定 JSON Schema：
  - `is_medical_image`
  - `modality` / `body_part` / `laterality`
  - `findings[]`
  - `impression`
  - `measurements[]`
  - `uncertainty[]`
  - `quality`
- 优先使用 `response_format=json_schema`；不支持时可通过 `RADAR_OUTPUT_FORMAT=json_object` 降级。
- 解析器先尝试 JSON，失败再按“影像所见/影像印象”标题拆分，最后才报 502。
- 模型明确返回“不是医学影像”时，直接 422，不落库。

**取舍**：部分视觉模型只支持 `json_object` 或纯文本。因此没有把 JSON 当作唯一路径，而是保留确定性标题回退。这样兼容性更好，但回退结果的字段完整度不如 JSON。

### 4.4 幂等、审计与可复现

**问题**：重复点击会重复调用模型、重复计费；旧记录只有 `model_id`，无法说明“这份结论对应哪张图、哪版提示词、哪次请求”。

**做法**：

- 以 `sha256(content) + kind + note` 查询同 encounter 的既有记录。
- 非降级结果直接复用，返回 `reused=true`；降级结果允许重试。
- `ImagingStudy` 新增：
  - `sha256`、`mime`、`width/height`、`original_width/original_height`、`bytes`
  - `prompt_version`、`request_id`、`latency_ms`
  - `quality`、`status`、`raw_output`
  - `reviewer_id`、`reviewed_at`
- 审计记录分析、复用、确认、拒绝、导入事实等动作。

**取舍**：不保存原图意味着无法在事后重新跑同一张图；这是隐私与存储成本的折中。至少通过 SHA256 可以证明“当时分析的是哪份内容”，并保留原始输出摘要。

### 4.5 明确状态机，避免模型输出直接成为事实

状态流转：

```text
draft --医生确认--> confirmed --导入--> ClinicalFact(pending)
  |                     |
  +--医生拒绝--> rejected
```

- `draft`：模型刚生成，不能进入审查。
- `confirmed`：医生确认，可进入审查证据链，可导入事实。
- `rejected`：医生拒绝，不进入审查；已导入事实的记录不允许直接拒绝，避免证据链自相矛盾。
- `ClinicalFact` 仍是 `pending`，必须在事实核对中再次确认。

这是本次改造最重要的安全边界：**模型看图和模型写病历是两件事，不能因为读图成功就自动写事实。**

### 4.6 审查接入：从“正则猜”到“证据判断”

旧审查只有一条规则：

```python
if any(d in current_text for d in ("脑出血", "脑梗死", "颅脑损伤")) \
        and not re.search(r"CT|MRI|影像|头颅", current_text):
    add("triad_missing_imaging", ...)
```

问题是：

- 医生做了影像但没粘文本，仍误报缺影像；
- 文本写“未行 CT”也会命中 `CT`；
- 无法判断影像结论与诊断是否矛盾。

新做法：

- `review_bundle` 只读取 `status=confirmed` 的影像。
- 有已确认影像时不再报 `triad_missing_imaging`。
- 诊断“脑出血/脑梗死”与已确认影像“未见出血/未见梗死”冲突时，生成 `triad_imaging_conflict`（红色）。
- 影像降级、质量差或文本为空时，生成 `imaging_degraded`（黄色），不作为确定性依据。
- 影像证据写入 finding 的 `evidence`，格式为：

```json
{"kind": "imaging", "ref": "<study_id>", "quote": "影像印象原文"}
```

- `ReasonablenessRun` 保存 `imaging_evidence` 快照，保证同一文档版本重放时证据不漂移。
- 证据图新增 `source=imaging`、`type=imaging` 节点，并允许与 finding 建立 `supported_by` / `contradicts` 边。

**取舍**：当前只覆盖“缺影像”和“诊断—影像直接矛盾”两类高价值规则，没有做影像征象级的指南匹配。后者需要更细的影像术语和指南映射，属于下一阶段。

## 5. 循证证据分层

改造后，证据链明确分为四层：

```mermaid
flowchart LR
  A[原始影像 SHA256] --> B[ImagingStudy 模型所见/印象]
  B -->|医生确认| C[审查影像证据 imaging_evidence]
  B -->|医生确认 + 导入| D[ClinicalFact pending]
  D -->|医生确认| E[已确认临床事实]
  C --> F[审查 finding / 评分]
  E --> F
  G[本地指南 / 网络检索] --> F
  F --> H[证据图 conclusion]
```

关键点：

- **影像证据**不等于**临床事实**；
- **模型输出**不等于**指南依据**；
- **指南检索**仍然独立，不因为影像文本而自动扩大查询；
- 每个结论都能回溯到 study、原文 quote、模型版本和时间。

## 6. 错误语义

| 状态 | 含义 | 前端表现 |
| --- | --- | --- |
| 413 | 请求体超过 `RADAR_MAX_BYTES` | 提示压缩/降低分辨率 |
| 422 | 非图片、DICOM、格式不支持、非医学影像、参数不合法 | 提示更换文件或修改参数 |
| 502 | 模型空响应、拒答、JSON 无法解析 | 提示重试或人工录入 |
| 503 | 未配置、鉴权失败、限流、超时、服务不可用 | 提示稍后重试，不阻断书写 |

改造前所有 HTTP 错误都映射成 503，导致 401/413/429 无法被正确识别和重试；现在按语义拆分。

## 7. 数据模型变化

`imaging_studies` 新增：

```text
document_id, reviewer_id, note
prompt_version, request_id, sha256, mime
width, height, original_width, original_height, bytes
raw_output, quality, status, error_code, latency_ms, reviewed_at
```

`reasonableness_runs` 新增：

```text
imaging_evidence JSON
```

迁移：`backend/migrations/versions/n4o5p6q7r8s9_imaging_evidence.py`。

## 8. 前端交互

- 上传前做大小/类型预检，避免把明显不合法的文件发给后端。
- 增加“临床补充”输入，后端原本支持 `note`，但旧前端从未传。
- 挂载/切换患者时加载历史影像，避免刷新后丢失。
- 显示 `draft/confirmed/rejected`、降级、模型、时间、尺寸。
- **确认后才能填入本次输入**，避免未确认的模型文本直接进入病历并绕过审查证据。
- 确认后可“导入为事实”，生成待核对 `ClinicalFact`。
- 审查面板新增“影像证据”卡片，显示印象、所见、模型、时间、SHA 短码和降级状态。

## 9. 测试

新增/覆盖：

- 无端点 → 503；
- 伪造图片 → 422；
- 超限 → 413；
- 结构化 JSON 解析、标题回退、空响应、非医学影像；
- 图像缩放、JPEG 重编码、原始尺寸保留；
- 同一图片重复提交幂等；
- 确认前导入事实 → 409；
- 确认后导入事实 → 生成 pending ClinicalFact，重复导入返回同一条；
- 草稿影像不进入审查；
- 已确认影像不再误报缺影像；
- 诊断与影像矛盾 → 红色 `triad_imaging_conflict`；
- 证据图包含 imaging 节点；
- 拒绝影像不进入 review bundle。

验证结果：

```text
后端：235 passed, 20 skipped
前端：npm run build（vue-tsc + vite）通过
迁移：临时 SQLite 上 alembic upgrade head 通过
```

前端 `npm test` 的音频用例依赖本机 `ffmpeg/ffprobe`，当前环境缺失，失败与本次改动无关。

## 10. 配置与上线注意

```dotenv
RADAR_ENABLED=true
RADAR_BASE_URL=                 # 留空 -> TEXT_MODEL_BASE_URL
RADAR_MODEL_NAME=               # 必须是视觉模型，如 qwen-vl-max
RADAR_API_KEY=                  # 留空 -> TEXT_MODEL_API_KEY
RADAR_TIMEOUT_SECONDS=60
RADAR_MAX_CONCURRENCY=2
RADAR_MAX_BYTES=20971520
RADAR_MAX_IMAGE_DIMENSION=2048
RADAR_JPEG_QUALITY=88
RADAR_TRUST_ENV=false
RADAR_RETRY_ATTEMPTS=1
RADAR_OUTPUT_FORMAT=json_schema
```

重点：

1. `RADAR_MODEL_NAME` 必须是视觉模型；纯文本模型会返回 400/422 或空结果。
2. 若模型不支持 `json_schema`，把 `RADAR_OUTPUT_FORMAT` 改为 `json_object`。
3. 医院网络需要代理时，设置 `RADAR_TRUST_ENV=true` 并确认代理可用。
4. DICOM/NIfTI 不在本链路支持范围，需要先转换。
5. 原图不入库；如果合规要求留存，应接入加密对象存储和独立保留策略，而不是直接写数据库。

## 11. 后续可做

- DICOM 序列/窗宽窗位预处理与多帧上传。
- 视觉模型流式输出，进一步降低首字延迟。
- 影像征象级术语抽取（中线移位、脑室积血、占位效应等）与指南映射。
- 影像前后对照（同一患者多次检查的趋势）。
- 将确认后的影像术语加入指南召回查询，但必须与“未确认草稿”严格隔离。
- 全局 AsyncClient 生命周期管理与指标（TTFT、p95、超时率、降级率、复用率）。
