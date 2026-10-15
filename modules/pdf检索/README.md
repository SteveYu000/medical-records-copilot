# pdf检索 · 分块混合检索方案（审阅稿）

> 目标：对 `modules/pdf分块/` 已切好的块做**混合检索**，**按 HyKGE 的方式建库**，并支持**后期上传 Markdown → 增量入库与领域微调**。
> 本文是四个方案的对比索引；每个方案单独成文，供审阅选型。

---

## 1. 背景与目标

- **输入**：`modules/pdf分块/` 的分块产物（当前“最终版”为父子分块）。
- **检索范式**：混合检索 = 稠密向量（语义）+ 稀疏词法（BM25/关键词）+ 重排（rerank）。
- **建库基线**：遵循 `一些辅助项目/HyKGE` 的做法——离线产出“嵌入 checkpoint + 文档存储 + 向量索引”工件，查询时编码→召回→重排；可选叠加 Neo4j 知识图谱。
- **演进要求**：系统上线后允许**上传新的 Markdown**，触发增量入库；并支持用新语料对**嵌入模型 / 重排模型做领域微调**后热切换。
- **交付形态**：既能作为独立脚本跑批，也能被现有 `medical-records-copilot/backend`（FastAPI）以 provider/service 方式调用。

---

## 2. 输入数据（已确认）

分块产物（每个源文档一个 jsonl，字段统一）：

```
medical-records-copilot/modules/pdf分块/父子分块算法（最终)/output/
  data.jsonl
  病历书写规范-人工转录.jsonl
  临床医嘱速查手册-人工转录.jsonl
```

单条记录字段：

| 字段 | 含义 |
|---|---|
| `index` | 序号 |
| `chunk_id` | 父块 id；子块为 `父块id#s{i}` |
| `heading_path` | 章节路径 |
| `block_types` | `["parent"/"child", 块类型]` |
| `split_strategy` | `parent_结构切分1.0` / `child_每句` |
| `char_len` | 字符数 |
| `parent_id` | 父块为 `null`；子块指向父块 |
| `parent_child_index` / `parent_child_count` | 子块序号 / 父块子块数 |
| `content` | 文本 |

可选的其它切分产物（用于对照/融合）：`切分_UltimateRAG/`、`切分_结构切分1.0/`、`切分_语义分块/`、`切分_父子分块/`。

原文全文：`父子分块算法（最终)/data/*.md`。

---

## 3. HyKGE 建库基线（四个方案共同遵循）

HyKGE 的“库”由两部分组成：

1. **DOC（文档库，离线工件）**：`SentenceTransformer` 编码 → 归一化 → FAISS 内积索引；
   工件三件套：`checkpoint_<enc>/`（编码模型）+ `document_<enc>.pkl`（文档/句子表）+ `faiss_index_<enc>.bin`。
   查询：`encode(query)` → `faiss.search(TopK)` → 阈值过滤。见 `models/document_retrieval/DOCLinker.py`、`test/faiss_dataset_test.py`。
2. **KG（可选，Neo4j）**：`Entity / Document / Chunk` 节点与约束，实体合并、关系规整（`indomain/src/neo4j_loader.py`）。

查询侧流水线（`server.py`）：`HO(查询扩展/HyDE)` → `NER` → `KG 召回(实体链接+路径)` + `DOC 召回(向量)` → `Filter(reranker 重排)` → 组装 prompt。重排用 `bge-reranker-v2-m3`。

**四方案都以“离线工件 + 查询侧召回重排”为骨架**，差异在于：向量/稀疏后端、是否建 KG、服务形态、微调闭环。

---

## 4. 四方案一览

| 维度 | A 本地工件版 | B 混合检索·父子索引 | C 嵌入式向量库+图谱 | D 框架化+微调闭环 |
|---|---|---|---|---|
| 检索 | 稠密 + 重排 | 稠密 + BM25 + RRF + 重排 | 稠密+BM25 + 图谱 + 重排 | 稠密 + BM25 + Fusion + 重排 |
| 存储 | FAISS 文件 + pkl | FAISS 文件 + pkl + BM25 索引 | Chroma/pgvector + Kùzu（嵌入式） | 向量库（Chroma/pgvector/Milvus） |
| 知识图谱 | 无 | 无 | 有（Kùzu 嵌入式，HyKGE 语义） | 可选 |
| 增量上传 MD | 追加/重建索引 | 热追加 + 定期重建 | upsert/delete（幂等） | IngestionPipeline |
| 领域微调 | 换/微调编码模型 | 编码模型 + 重排可替换/微调 | 换编码模型重建 collection；重排可微调 | 一体化微调闭环 |
| 依赖 | 少（faiss + ST） | 中（faiss + BM25 + 重排） | 中（chromadb/kuzu/BM25，**免部署**） | 最重（框架 + 库） |
| 规模 | 小-中（十万级） | 中（百万级内） | 中-大（单机十万~百万级） | 中-大 |
| 落地速度 | 最快 | 快 | 中 | 中 |
| 适合 | 快速验证/离线 | 效果优先的自建服务 | 免部署、要过滤/图谱推理 | 工程化/持续微调 |

---

## 5. 推荐

- **先落 B**：效果与成本最平衡，天然用上“父子分块”（子块召回、父块补上下文），且完全离线可复现，能直接对 `pdf分块` 的 jsonl 建库。
- 需要 **KG 推理/可过滤/可删改的增量入库** 但不想运维服务时，选 **C（嵌入式，免部署）**。
- **D** 作为“上传 MD → 微调”闭环的工程化目标形态，可作为 B/C 之后的上层。
- **A** 保留为最小可跑基线（对照 HyKGE 原始形态）。

---

## 6. 目录约定（最终都落在本文件夹）

```
modules/pdf检索/
├─ README.md                 # 本文件（方案索引）
├─ 方案A_HyKGE本地工件版.md
├─ 方案B_混合检索父子索引.md
├─ 方案C_嵌入式向量库与图谱.md
├─ 方案D_框架化与微调闭环.md
├─ index/                    # 建库工件（checkpoint/pkl/faiss/bm25/...）
├─ data/                     # 待入库的 md / 分块 jsonl
├─ uploads/                  # 后台上传的 Markdown
└─ scripts/                  # build_index / ingest / search / finetune
```

> 四个方案共享：输入的块格式、`parent_id` 父子回溯、上传/微调的接口契约；差异只在存储与检索实现。
