# 方案 A｜HyKGE 本地工件版（FAISS + pkl + SentenceTransformer）

## 1. 定位

最小可跑、**最贴近 HyKGE 原始形态**的方案：离线产出“编码 checkpoint + 文档 pkl + FAISS 索引”三件套，查询时向量召回 + 重排。不引入任何外部服务（无向量库、无 Neo4j、无 ES）。

适合：快速验证效果、单机离线环境、作为其它方案的对照基线。

## 2. 架构

```mermaid
flowchart LR
  MD[上传/已有 Markdown 或分块 jsonl] --> CHUNK[分块产物 / 离线切块]
  CHUNK --> ENC[SentenceTransformer 编码\nbge-m3]
  ENC --> PKL[(document.pkl\n块表)]
  ENC --> FAISS[(faiss_index.bin\nIndexFlatIP)]
  Q[query] --> QE[可选 HyDE 扩展]
  QE --> QENC[query 编码]
  QENC --> FAISS
  FAISS --> RR[bge-reranker-v2-m3 重排]
  RR --> OUT[TopN 块 + 父块上下文]
```

## 3. 建库（遵循 HyKGE 的工件方式）

对照 HyKGE：`checkpoint_<enc>/` + `document_<enc>.pkl` + `faiss_index_<enc>.bin`（见 `HyKGE/models/document_retrieval/DOCLinker.py`）。

- 编码模型：`bge-m3`（本机已缓存权重，`BAAI/bge-m3`，1024 维）。也可换 GTE/Piccolo 以与 HyKGE 对齐。
- 建库脚本 `scripts/build_index.py`：
  1. 读取 `modules/pdf分块/**/output/*.jsonl`（默认取“父子分块（最终）”）；
  2. **子块**作为召回单元、**父块**作为返回上下文（`Content = child.content`，`ParentContent = parent.content`）；
  3. `model.encode(texts, normalize_embeddings=True)` → `faiss.IndexFlatIP(1024)`；
  4. 落盘：`index/document.pkl`（DataFrame：`chunk_id / parent_id / heading_path / content / parent_content`）、`index/faiss_index.bin`、`index/checkpoint/`（软链或复制 bge-m3）。
- 检索脚本 `scripts/search.py`：`encode(query)` → `index.search(k)` → 过滤 `sim < 阈值` → rerank。

## 4. 检索流程（混合性说明）

- 稠密：FAISS 内积（归一化向量）。
- “混合”仅体现在 **向量召回 + 重排**；不含 BM25/关键词召回（如需关键词能力请选 B/C）。
- 重排：`bge-reranker-v2-m3`（本机需 `FlagEmbedding` 或 `sentence_transformers` 加载）。
- 返回：TopN 子块，并携带其 `parent_content` 与 `heading_path`。

## 5. 增量上传 Markdown

- `scripts/ingest.py <md>`：调用 `pdf分块` 的 `ParentChildChunker`（或直接复用已产出 jsonl）→ 生成子块 → 编码 → `index.add(new_vecs)` → 追加 `document.pkl`。
- FAISS `IndexFlatIP` 支持 `add` 在线追加；每 N 次上传后 `scripts/reindex.py` 全量重建，回收删除项（Flat 索引不支持删除，需重建）。
- 幂等：以 `chunk_id`（`父块id#s{i}`）判重，避免重复入库。

## 6. 领域微调

- **编码模型**：用上传语料构造 (query, positive) 对，对 bge-m3 做对比学习微调（可参考 FlagEmbedding/BGE 训练示例）→ 产出新 `checkpoint/` → 重建 `faiss_index.bin`。
- **重排模型**：用 (query, 正/负块) 微调 bge-reranker。
- 因为入库是“编码 + 索引”，**换模型即重建索引**；本方案工程上最简单。

## 7. 目录与接口

```
modules/pdf检索/
├─ scripts/
│  ├─ build_index.py     # 建库
│  ├─ search.py          # 检索 CLI
│  ├─ ingest.py          # 上传 MD → 增量入库
│  └─ reindex.py         # 全量重建
├─ index/
│  ├─ document.pkl
│  ├─ faiss_index.bin
│  └─ checkpoint/        # bge-m3 或微调后模型
└─ config.json           # enc_model / topk / threshold / reranker
```

可选提供给后端：`SearchProvider.search(query, topk) -> list[Chunk]`，与 `backend/app/providers.py` 的 provider 风格一致。

## 8. 依赖

- 必需：`faiss-cpu`、`sentence-transformers`(或 `FlagEmbedding`)、`transformers`、`torch`（已装）、`numpy`/`pandas`（已装）。
- 本机现状：`transformers/torch/numpy/pandas` 已具备；**缺 `faiss`、`sentence_transformers`**（需安装）。

## 9. 优缺点

| 优点 | 缺点 |
|---|---|
| 最贴近 HyKGE，迁移成本低 | 只有稠密+重排，关键词/长尾召回弱 |
| 纯本地、离线、可复现 | Flat 索引删除需重建，规模上限低 |
| 依赖少、落地最快 | 无标量过滤、多租户、并发能力 |

## 10. 里程碑

1. 装 `faiss-cpu` + `sentence-transformers`；跑通 bge-m3 编码。
2. `build_index.py` 对三份 jsonl 建库，`search.py` 验证 TopN。
3. 接重排，评估 nDCG/recall。
4. `ingest.py` 打通上传 MD 增量；`reindex.py` 兜底。
5. （可选）微调编码/重排模型并重建。

## 11. 风险

- 纯向量召回对**术语精确匹配**（药名、缩写）不友好 → 需重排或升级到 B/C。
- 单机内存/CPU 编码吞吐有限（参考：本机 bge-m3 CPU 约数十句/秒）。
