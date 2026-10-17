# 指南检索（F-05）接入说明

把 `modules/pdf检索` 的混合检索能力接入本工作站：医生在“编辑/确认”阶段可检索**院内指南**要点，
用于对照核对；**指南内容不写入病历正文**（PRD 硬约束）。

## 架构

```
前端 KnowledgePanel（工作站“编辑”阶段右侧依据栏）
   → 主后端 /api/knowledge/*（app/modules/knowledge）
      → HTTP 调用独立检索服务（modules/pdf检索，PDF_RETRIEVAL_URL）
         → bge-m3 稠密 + BM25 稀疏 → RRF 融合 → 父块回溯
```

主后端**不**在本进程加载 bge-m3/Chroma，仅做 HTTP 代理（依赖轻、可独立部署；检索服务不可用时返回 503）。

## 后端接口（`app/modules/knowledge/`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/knowledge/health` | 代理检索服务健康检查 |
| GET | `/api/knowledge/search?q=&topk=&doc=` | 关键词检索指南要点 |
| GET | `/api/encounters/{encounter_id}/guidelines?topk=` | 依据本次住院**已确认临床事实**自动检索（无已确认事实则返回空） |
| POST | `/api/knowledge/cache/clear` | 清空指南检索缓存（**仅管理员**） |

配置：`PDF_RETRIEVAL_URL` 默认**留空（关闭指南检索）**；本地 `backend/.env.example` 设为 `http://localhost:8077`，
容器编排（`compose.yml`）设为 `http://host.docker.internal:8077`。留空时相关接口返回 503。

### Redis 结果缓存

指南检索是只读且相对昂贵的操作，命中缓存可显著降低检索服务与嵌入开销。（实测 639ms → 10ms）

| 配置 | 默认 | 说明 |
|---|---|---|
| `CACHE_ENABLED` | `true` | 关闭后所有请求直连检索服务 |
| `KNOWLEDGE_CACHE_TTL_SECONDS` | `300` | 命中缓存的 TTL（秒） |
| `CACHE_MAX_VALUE_BYTES` | `262144` | 单条缓存值上限，超过则跳过写入（防共享 Redis 内存无界增长） |
| `REDIS_URL` | `redis://localhost:6379/0` | 复用既有 Redis（与 Celery 同一实例） |

- 缓存键：`mrc:knowledge:<sha1(index_version|query|topk|doc)>`；`index_version` 取自检索服务 `/health` 的
  `active_release`（30 秒探测一次），**重建索引/激活新模型后键自然失效**，无需手工清理。
- 值为检索结果 JSON；响应体含 `cached` 字段（`false` 直连 / `true` 命中），前端「依据栏」显示“（缓存命中）”。
- **优雅降级 + 退避**：`CACHE_ENABLED=false` 或 Redis 不可用时视为未命中；连接/读写失败后暂停缓存 30 秒再重试，
  不会因一次瞬时故障永久关闭，也不会让每个请求都等待超时。
- 如需强制刷新，管理员可调用 `POST /api/knowledge/cache/clear`（或等待 TTL 过期）。

## 前端

- `frontend/src/workstation/KnowledgePanel.vue`：关键词检索 + “按本次已确认事实检索”，展示命中要点与父块上下文。
- 挂载于 `RoundWorkbench.vue` “编辑”阶段右侧依据栏（`reference-panel`）。
- `frontend/src/api.ts`：`searchKnowledge()` / `getGuidelines()`。

## 运行检索服务

```bash
cd modules/pdf检索
python scripts/build_index.py                 # 首次或数据更新后建库
python -m uvicorn api:app --host 127.0.0.1 --port 8077
```

主后端按 `.env` 的 `PDF_RETRIEVAL_URL` 访问该服务。

## 注意

- 检索服务与主后端的依赖不同（前者含 torch/transformers/chromadb），建议独立进程/容器运行。
- Windows 下 Chroma/Kùzu 需要纯 ASCII 路径，`modules/pdf检索/scripts/common.py` 已做临时目录回退。
- 若上传了新指南或微调了模型，需重建索引后再检索。
