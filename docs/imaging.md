# 影像输入（视觉模型 + 医生确认 + 审查证据链）

把医学影像交给 OpenAI 兼容的多模态大模型读图，生成结构化的「影像所见 / 影像印象」。模型输出只是**草稿**：
必须由医生确认后才会进入合理性审查与证据图，且不会自动成为 `ClinicalFact` 或改写病历。

## 调用链

```mermaid
flowchart LR
  A[前端选图 + 检查类型 + 临床补充] --> B[浏览器大小/类型预检]
  B --> C[POST /api/encounters/{id}/imaging]
  C --> D[Content-Length/流式大小上限]
  D --> E[Pillow 解码 + EXIF 去除 + 缩放 + JPEG 重编码]
  E --> F[SHA256 幂等检查]
  F -->|命中| G[返回既有 study]
  F -->|未命中| H[异步视觉模型 chat/completions]
  H --> I[JSON Schema 解析 + 错误分类]
  I --> J[ImagingStudy status=draft]
  J --> K[医生确认 confirmed / 拒绝 rejected]
  K --> L[review_bundle 进入合理性审查]
  L --> M[证据图 imaging 节点]
  K --> N[导入为待核对 ClinicalFact]
```

## 接口

| 路径（加 `/api`） | 方法 | 说明 |
| --- | --- | --- |
| `/encounters/{id}/imaging` | GET | 本次住院历次影像（草稿/已确认/已拒绝） |
| `/encounters/{id}/imaging` | POST | 原始二进制 body；查询参数 `kind`（ct/mri/xray/other）、`filename`、`note`、`document_id` |
| `/imaging/{study_id}` | GET | 单条影像记录 |
| `/imaging/{study_id}/decision` | POST | `{"status":"confirmed"}` 或 `{"status":"rejected"}` |
| `/imaging/{study_id}/import-fact` | POST | 将**已确认**影像结论导入为待核对 `ClinicalFact` |

`POST` 返回 `{study, text, reused}`。错误语义：

- `413`：请求体超过 `RADAR_MAX_BYTES`；
- `422`：非图片、DICOM/NIfTI、格式不支持、模型判断不是医学影像、参数不合法；
- `502`：模型返回空/拒答/JSON 无法解析；
- `503`：未配置、鉴权失败、限流、超时或模型服务不可用。

## 配置（backend/.env）

```dotenv
RADAR_ENABLED=true
RADAR_BASE_URL=                 # 留空 -> TEXT_MODEL_BASE_URL
RADAR_MODEL_NAME=               # 必须是视觉模型，如 qwen-vl-max；留空 -> TEXT_MODEL_NAME（通常不支持读图）
RADAR_API_KEY=                  # 留空 -> TEXT_MODEL_API_KEY
RADAR_TIMEOUT_SECONDS=60
RADAR_MAX_CONCURRENCY=2
RADAR_MAX_BYTES=20971520
RADAR_MAX_IMAGE_DIMENSION=2048
RADAR_JPEG_QUALITY=88
RADAR_TRUST_ENV=false
RADAR_RETRY_ATTEMPTS=1
RADAR_OUTPUT_FORMAT=json_schema  # json_schema | json_object | text
```

`/api/config` 返回 `imaging.available`、模型名、上传上限与输出格式，前端据此禁用/提示。

## 数据与循证

`ImagingStudy` 保存：模型、提示词版本、请求 ID、原始 SHA256、MIME、原始/压缩尺寸、字节数、
结构化所见/印象、质量、耗时、草稿/确认状态、确认人/时间。**不保存原始影像**；原始影像留在医院边界内，
只发送去 EXIF、缩放后的 JPEG。

审查规则：

- 只有 `status=confirmed` 的影像进入 `review_bundle`；
- 有已确认影像时不再误报 `triad_missing_imaging`；
- 诊断「脑出血/脑梗死」与已确认影像的「未见出血/未见梗死」直接矛盾 → `triad_imaging_conflict`（红色）；
- 降级/低质量影像 → `imaging_degraded`（黄色），不作为确定性依据；
- 审查结果保存 `imaging_evidence` 快照，证据图包含 `source=imaging` 节点；
- 影像结论导入事实后仍是 `ClinicalFact(status=pending)`，需在事实核对中确认。

## 前端

工作站「录入」阶段 → 展开 **影像输入** → 选择 CT/MRI/X 光文件 → 可填临床补充 → `调用影像模型分析`
→ 查看结构化结果与历史记录 → `确认结论` → 可 `导入为事实` → `填入本次输入`。
移动端同样支持，确认后才进入审查证据链。

> 免责：模型输出仅供参考，须医生核对。DICOM/NIfTI 需先转换为 PNG/JPEG 截图。
