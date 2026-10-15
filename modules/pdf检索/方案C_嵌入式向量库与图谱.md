# 方案 C｜嵌入式向量库与图谱增强（Chroma / pgvector + Kùzu，免部署）

## 1. 定位

保持 C 的目标（**规模化、可过滤、可 upsert/删除、图谱推理、长期维护**），但**不引入任何独立服务**：向量用**嵌入式向量库**（Chroma 本地持久化，或复用已有 Postgres 的 pgvector），图谱用**嵌入式图库 Kùzu**（Cypher，本地文件）替代 Neo4j。所有状态都在本机文件/现有数据库里，无需额外进程。

适合：想要 C 的能力但不想运维 Milvus/Neo4j 的团队。

## 2. 架构

```mermaid
flowchart TB
  subgraph 摄取
    MD[上传/已有 MD] --> SPLIT[父块/子块]
    SPLIT --> EMB[bge-m3 编码]
    SPLIT --> KGX[实体/关系抽取]
    EMB --> VDB[(Chroma 持久化\n或 pgvector)]
    KGX --> GRAPH[(Kùzu 嵌入式图\ngraph.kuzu)]
  end
  subgraph 查询
    Q[query] --> NER[NER 医学实体]
    Q --> QE[bge-m3 稠密]
    Q --> SP[BM25 稀疏]
    NER --> EL[实体链接]
    EL --> GRAPH --> PATH[子图路径/描述]
    QE --> VDB
    SP --> VDB
    VDB --> FUSE[RRF 融合]
    PATH --> FUSE
    FUSE --> RR[bge-reranker-v2-m3]
    RR --> OUT[TopN 块 + 父块 + 图谱证据]
  end
```

## 3. 建库

### 3.1 向量库（嵌入式，稠密 + 稀疏混合）

**默认：Chroma（嵌入式持久化）**
- `chromadb.PersistentClient(path="index/chroma")`，collection `chunks`。
- 向量：`bge-m3`（1024 维）编码**子块**；`metadatas` 存 `doc_id / heading_path / block_type / parent_id / is_parent`，`ids` 用 `chunk_id`。
- 原生能力：按 id `upsert` / `delete`、按 metadata `where=` 过滤、`query` 稠密召回。
- 稀疏：Chroma 无内建 BM25 → **进程内 BM25**（`rank_bm25` + `jieba`）与稠密结果在应用层 RRF 融合（与方案 B 相同做法）。

**可选：pgvector（复用已有 Postgres，不新增服务）**
- 若后端已用 Postgres，启用 `pgvector`（`vector` 与 `sparsevec` 类型）+ 全文检索 `tsvector` GIN。
- 一次查询同时拿到：`<=>` 向量近邻 + `ts_rank` 词法得分 + `WHERE` 标量过滤，在 SQL 里融合 → 混合检索最“原生”。

### 3.2 知识图谱（Kùzu，嵌入式，对齐 HyKGE 语义）

- `kuzu.Database("index/graph.kuzu")`，用 Cypher（与 Neo4j 语法高度一致）建模：
  - 节点：`Entity`（类型作为 label）、`Document`、`Chunk`；主键 `Entity.id / Document.doc_id / Chunk.chunk_id`（Kùzu 用 `PRIMARY KEY`）。
  - 关系：`CONTAINS`（Document→Chunk）、实体间关系（类型 `UPPER_SNAKE_CASE`）。
- 移植 `HyKGE/indomain/src/neo4j_loader.py` 的语义：
  - 属性合并 `_merge_properties`（同 id 冲突时取更长/合并列表）；
  - 用 **Cypher `MERGE`** 做幂等写入（代替 Neo4j 的 APOC `mergeNodes`：Kùzu 无 APOC，用 `MERGE` + `SET`/`ON MATCH` 手写等价逻辑）。
- 作用：`chunk_id / doc_id` 同时是向量主键与图节点主键，两库天然对齐。

> 更轻量替代：若只想要“实体共现/邻近”，可用 `NetworkX` 内存图（无需落盘），但不具备 Cypher/持久化。

## 4. 检索流程

1. `NER`（医学实体；可先用 `jieba`+词典/规则，再上 W2NER 或 LLM）。
2. 实体链接 → Kùzu 取 `max_hop` 子图路径/实体描述。
3. 混合召回：Chroma 稠密 TopK_d + BM25 TopK_s（或 pgvector 的向量+全文）。
4. 融合：RRF（图谱证据可作为额外一路）。
5. 重排：`bge-reranker-v2-m3` 取 TopN。
6. 父块扩展：命中子块 → 取 `parent_content`。

配置沿用 HyKGE 风格：`KG_module{KG_ENABLE, USE_PATH, max_hop, knowledge_format_choice}`、`Filter_module{TOP_SIM, use_reranker}`、`DOC_module{TopK, threshold}`。

## 5. 增量上传 Markdown

- `POST /ingest`：md → 切块 → 编码 → **Chroma `upsert(ids=chunk_id, ...)`（幂等，天然支持更新/删除）**；BM25 语料追加并定期重算 IDF。
- 图谱增量：抽取实体/关系 → Kùzu `MERGE`（幂等）；删除文档用 `MATCH ... DETACH DELETE`（Kùzu 支持）。
- 比方案 A/B 的“全量重建”更优雅；比 Milvus/Neo4j 版**免运维**。

## 6. 领域微调

- 嵌入：换微调后的 bge-m3 → Chroma 重建 collection（或 pgvector 建新表后原子切换）。
- 重排：微调 bge-reranker-v2-m3 热切换。
- 图谱侧“微调”= 更新抽取 prompt / 词典 / 实体归一规则。

## 7. 依赖

- 嵌入式：`chromadb`（或 `pgvector`+已有 Postgres）、`kuzu`、`rank_bm25`、`jieba`（已装）、`sentence-transformers`/`FlagEmbedding`、`torch/transformers`（已装）。
- **无需** Milvus / Qdrant / Neo4j / Elasticsearch，也无需 docker。
- 本机缺：`chromadb`、`kuzu`、`rank_bm25`、`sentence_transformers`（按选装）。

## 8. 优缺点

| 优点 | 缺点 |
|---|---|
| 免部署、单机即可，能力接近服务型库 | 生成级规模仍在单机（Chroma/Kùzu 非分布式） |
| Chroma 原生 upsert/delete + 元数据过滤 | Chroma 无内建稀疏 → 仍需应用层 BM25 融合 |
| Kùzu 用 Cypher，可低成本移植 HyKGE 的图谱逻辑 | Kùzu 生态/工具链不如 Neo4j 成熟 |
| 幂等增量，无需频繁全量重建 | 无多租户/权限内建（需应用层实现） |
| 与现有 FastAPI/worker 易集成 | 高并发下需自行加缓存/多进程一致性 |

## 9. 里程碑

1. 装 `chromadb` + `kuzu`；用“父子分块（最终）”三份 jsonl 建 collection 与图。
2. 跑通 Chroma 稠密 + BM25 融合 + 重排。
3. 预置实体/词典，接 Kùzu 子图路径，做 KG+向量双源。
4. `/ingest` 幂等增量（向量 upsert + 图 MERGE）。
5. 评测 recall@k/nDCG，对比 B。

## 10. 风险

- 单机规模上限：Chroma/Kùzu 适合十万~百万级；更大再考虑 C2（服务化）。
- BM25 IDF 增量需定期重算；图谱质量依赖实体抽取准确率。
- Kùzu 若版本/语法变动，需维护移植层（Neo4j Cast 的等价 Cypher）。
