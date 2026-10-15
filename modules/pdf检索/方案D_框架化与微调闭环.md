# 方案 D｜框架化 + 领域微调闭环（LlamaIndex/LangChain + 向量库 + Hybrid）

## 1. 定位

以**成熟 RAG 框架**组装检索链路（Ingestion → Hybrid Retriever → Reranker），并把“**上传 Markdown → 自动构造训练样本 → 微调嵌入/重排 → 评估 → 热切换**”做成一体化闭环。存储工件目录仍兼容 HyKGE 约定，便于与 A/B/C 做 A/B 对比。

适合：希望长期迭代、持续用业务语料提升效果的工程化目标形态。

## 2. 架构

```mermaid
flowchart TB
  subgraph 摄取与微调闭环
    MD[上传 MD] --> PIPE[IngestionPipeline\n(复用 pdf分块 切块)]
    PIPE --> NODES[Node 集(含 parent 关系)]
    NODES --> VS[(向量库\npgvector/Chroma/Milvus)]
    NODES --> BM[(BM25 索引)]
    MD --> PAIR[训练样本生成\n(query, pos, hard-neg)]
    PAIR --> FT[微调 bge-m3 / reranker]
    FT --> EVAL[离线评测]
    EVAL -->|达标| SWAP[热切换模型版本]
  end
  subgraph 查询
    Q --> VR[VectorRetriever]
    Q --> BR[BM25Retriever]
    VR --> FUSE[QueryFusionRetriever/RRF]
    BR --> FUSE
    FUSE --> RR[bge-reranker-v2-m3]
    RR --> OUT[TopN + 父块]
  end
```

## 3. 组件选型

- 框架：**LlamaIndex**（或 LangChain/LangGraph，`langchain-core` 本机已装）。
- 切块：直接消费 `pdf分块` 已有 jsonl（父/子），不必重切；Ingestion 只做“入库 + 元数据”。
- 向量库：`pgvector`（复用现有 Postgres）或 `Chroma`（单机）或 Milvus（规模化）。
- 稀疏：`BM25Retriever`（jieba 分词）；融合：`QueryFusionRetriever`（RRF/相对分数）。
- 重排：`bge-reranker-v2-m3`（`SentenceTransformerRerank` 或 FlagEmbedding）。
- 生成：复用 `backend/app/providers.py` 的 LLM provider。

## 4. 检索流程

1. 查询改写/扩展（可选 HyDE、多查询）。
2. `VectorRetriever` + `BM25Retriever` 并行召回。
3. `QueryFusionRetriever` 融合。
4. `Reranker` 重排取 TopN。
5. **父子回溯**：Node 元数据带 `parent_id/parent_content`，命中子块返回父块（或 `AutoMergingRetriever` 思路）。
6. 输出结构化：`{chunk_id, score, content, parent_content, heading_path, sources}`。

## 5. 上传 Markdown → 微调闭环（方案重点）

- **入库**：`POST /ingest` 接收 md → 切块 → 写入向量库/BM25；题目可选“仅入库”或“入库并累积微调语料”。
- **样本生成**（`scripts/make_pairs.py`）：
  - 正样本：上传文档内的“问题标题/小节”与正文块；或 LLM 从块反生成问题（HyDE 的逆向）。
  - 难负样本：同章节/同文档内相似但不对应的块（hard negatives），可用当前模型 TopK 的非正例挖掘。
- **微调**：
  - 嵌入：对比学习（MultipleNegativesRankingLoss）微调 bge-m3。
  - 重排：交叉熵微调 bge-reranker-v2-m3。
- **评估**：`scripts/eval.py` 用留出问句算 recall@k / nDCG / MRR，对比新旧模型。
- **热切换**：模型版本目录 + `config.json` 指向；切换后重建向量索引（pgvector 可建新表并行后原子切换）。

## 6. 增量与运维

- 版本化：`models/embed/v1|v2`、`models/rerank/v1|v2`；`index` 随模型版本重建。
- 幂等：以 `chunk_id` 去重（上传块 id = `doc_id#父块#sN`）。
- 任务编排：celery/worker（复用 `backend/app/worker.py`）异步处理入库与微调。

## 7. 目录

```
modules/pdf检索/
├─ scripts/
│  ├─ ingest.py          # 上传 MD → 切块 → 入库
│  ├─ make_pairs.py      # 构造微调样本
│  ├─ finetune_embed.py
│  ├─ finetune_reranker.py
│  ├─ eval.py
│  └─ search.py
├─ retrievers/           # VectorRetriever / BM25Retriever / Fusion / Rerank 封装
├─ models/  embed/{base,v1,v2}  rerank/{base,v1}
├─ index/                # 与 HyKGE 兼容的工件目录（pkl/faiss 或向量库导出）
├─ uploads/
└─ config.json
```

## 8. 依赖

- LlamaIndex/LangChain 相关包、`pgvector`/`chromadb`、`rank_bm25`、`jieba`（已装）、`sentence-transformers`/`FlagEmbedding`、`torch/transformers`（已装）。
- 本机缺：`llama_index`、`sentence_transformers`、`rank_bm25`、向量库客户端（按选型安装）。

## 9. 优缺点

| 优点 | 缺点 |
|---|---|
| 组件成熟，混合检索/融合/重排开箱即用 | 抽象层多、依赖重、调试黑盒 |
| **微调闭环最完整**（样本→训练→评估→切换） | 需 GPU 训练；周期长 |
| 与现有 FastAPI/worker 易集成 | 早期落地不如 B 快 |
| 工件兼容 HyKGE，可横向对比 | 框架版本变动带来维护成本 |

## 10. 里程碑

1. 选向量库；用 `pdf分块` jsonl 建索引，跑通 Hybrid + Rerank。
2. `ingest.py` 打通上传 MD 入库。
3. `make_pairs.py` + 微调脚本，先小规模验证提升。
4. `eval.py` 离线评测与自动切换门槛。
5. 后台“上传→入库→（可选）微调→切换”全链路。

## 11. 风险

- 微调样本质量决定收益；需人工抽检。
- 框架与训练链路较重，建议先以 B 的效果为基线再引入。
