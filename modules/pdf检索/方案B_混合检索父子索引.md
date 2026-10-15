# 方案 B｜混合检索 · 父子索引（BM25 + bge-m3 + RRF + 重排，FastAPI）

## 1. 定位

在 HyKGE“离线工件 + 召回重排”骨架上，补齐**真正的混合检索**（稀疏 BM25 + 稠密向量 + 融合 + 重排），并充分利用 `pdf分块` 的**父子结构**：**子块建索引做精细召回，命中后回溯父块补上下文**。以 FastAPI 提供服务，可并入现有 `backend`。

适合：追求检索效果、单机/单团队自建、作为长期默认方案。

## 2. 架构

```mermaid
flowchart TB
  subgraph 建库(离线)
    MD[分块 jsonl / 上传 MD] --> SPLIT[父块/子块]
    SPLIT -->|子块文本| DENSE[bge-m3 编码]
    SPLIT -->|子块文本+jieba| BM25[BM25 倒排]
    DENSE --> FIDX[(faiss_index.bin)]
    BM25 --> BIDX[(bm25.pkl)]
    SPLIT --> STORE[(chunks.pkl\n子块+父块)]
  end
  subgraph 查询(在线)
    Q[query] --> QD[bge-m3]
    Q --> QS[jieba]
    QD --> FIDX
    QS --> BIDX
    FIDX --> RRF[RRF/加权融合]
    BIDX --> RRF
    RRF --> RR[bge-reranker-v2-m3]
    RR --> EXP[按 parent_id 回溯父块]
    EXP --> OUT[TopN + 父块上下文]
  end
```

## 3. 建库（HyKGE 工件风格 + 稀疏索引）

工件落 `index/`，沿用 HyKGE 命名便于对照：

| 工件 | 内容 | 对应 HyKGE |
|---|---|---|
| `checkpoint/` | bge-m3（或微调后） | `checkpoint_<enc>/` |
| `chunks.pkl` | 子块表（含父块引用） | `document_<enc>.pkl` |
| `faiss_index.bin` | 子块稠密向量索引 | `faiss_index_<enc>.bin` |
| `bm25.pkl` | BM25 语料/统计 + `chunk_ids` | 新增（HyKGE 无稀疏） |

- 稠密：`bge-m3` 编码**子块**，`normalize_embeddings=True` + `faiss.IndexFlatIP`（十万级）或 `IVF/HNSW`（更大规模）。
- 稀疏：`jieba` 分词（保留医学词，可加载自定义词典）→ `rank_bm25.BM25Okapi` 或自建倒排。
- 存储：`chunks.pkl` 保存 `chunk_id / parent_id / heading_path / block_type / content`；父块单独表 `parents.pkl`（`chunk_id → content`）。

## 4. 检索流程

1. **查询预处理**：可选 HyDE（LLM 生成假想答案再检索）与 query 改写（复用 `backend` 的 LLM provider）。
2. **双路召回**：稠密 TopK_d + BM25 TopK_s。
3. **融合**：RRF（`score = Σ 1/(k+rank)`）或加权归一化；去重。
4. **重排**：`bge-reranker-v2-m3` 对候选打分，取 TopN。
5. **父块扩展**：命中子块 → 依 `parent_id` 取父块全文；同父块去重合并。
6. **返回**：子块（定位）+ 父块（上下文）+ `heading_path`，供生成模型使用。

## 5. 服务接口（FastAPI）

`scripts/service.py`（或并入 `backend/app`）：

```
POST /search   { query, topk, alpha?, filters? } -> { hits:[{chunk_id,parent_id,score,content,parent_content,heading_path}] }
POST /ingest   { markdown | file }               -> { added, updated, skipped }
POST /reindex  { full: bool }                    -> { status }
GET  /health
```

- 与 `backend/app/providers.py` 的 provider 风格一致，作为可注入依赖。
- 检索与入库都在进程内完成，`index/` 为唯一状态。

## 6. 增量上传 Markdown

- `POST /ingest`：接收 md → 调用 `pdf分块` 的 `ParentChildChunker` 切块 → 编码新子块 → `faiss.add` + BM25 追加（BM25 需重算 IDF，采用“增量语料 + 定期重算”）→ 追加 `chunks.pkl/parents.pkl`。
- 去重：`chunk_id` = `父块id#s{i}`（或对 content 取 hash）；命中则更新内容并标脏。
- 删除/更新：Flat 索引不支持删除 → 标记删除 + 定期 `reindex`（HNSW 可用 tombstone）。
- 触发：上传后异步 worker（复用 `backend/app/worker.py` / celery）。

## 7. 领域微调

- **嵌入**：用上传 MD 构造 (query, positive, hard-negative) 微调 bge-m3 → 换 `checkpoint/` → 重建 `faiss_index.bin`。
- **重排**：用 (query, 正/负候选) 微调 bge-reranker-v2-m3。
- **BM25**：更新自定义词典与停用词（`jieba` 用户词典）；无须训练。
- 提供 `scripts/finetune_embed.py` / `finetune_reranker.py`，产出版本化模型目录，`config.json` 指定生效版本。

## 8. 目录

```
modules/pdf检索/
├─ scripts/
│  ├─ build_index.py   # 稠密+稀疏建库
│  ├─ ingest.py        # 上传 MD → 增量
│  ├─ search.py        # 检索（CLI/函数）
│  ├─ service.py       # FastAPI
│  └─ finetune_*.py
├─ index/  checkpoint/  chunks.pkl  parents.pkl  faiss_index.bin  bm25.pkl
├─ uploads/            # 后台上传的 md
└─ config.json         # topk_d/topk_s/融合方式/reranker/模型版本
```

## 9. 依赖

- 必需：`faiss-cpu`、`sentence-transformers`(或 `FlagEmbedding`)、`rank_bm25`（或自研倒排）、`jieba`（已装）、`torch/transformers`（已装）、`fastapi/uvicorn`（已装）。
- 本机缺：`faiss`、`sentence_transformers`、`rank_bm25`。

## 10. 优缺点

| 优点 | 缺点 |
|---|---|
| 真·混合检索，精确词 + 语义兼顾 | 需自建融合/重排，调参项多 |
| 父子索引天然适配已有分块 | BM25 增量需处理 IDF 重算 |
| 全离线、单机可跑、易复现 | 单机规模有限；无内建多租户/权限 |
| 与现有 FastAPI 后端易集成 | 删除/更新依赖重建 |

## 11. 里程碑

1. 建立 `chunks.pkl/parents.pkl` + bge-m3 稠密索引。
2. 接入 jieba+BM25，跑通 RRF 融合。
3. 接 bge-reranker 重排；用 50~100 条真实问句做 recall@k 对比（稠密 vs 混合）。
4. FastAPI `/search` `/ingest` 打通；异步 worker 增量。
5. 微调脚本 + 版本化模型目录。

## 12. 风险

- 融合权重/RRF 参数需按领域调；建议做离线评测集。
- 中文医学分词质量直接影响 BM25 → 维护自定义词典。
