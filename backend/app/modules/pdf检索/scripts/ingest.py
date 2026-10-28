# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""方案C 增量上传：Markdown → 父子分块 → Chroma upsert + BM25 语料追加 + Kùzu MERGE。

既可作为 CLI 运行，也可被 api.py 复用（ingest_file）。

用法：
    python scripts/ingest.py path/to/new.md
    python scripts/ingest.py path/to/*.md

说明：
    - 复用 `pdf分块/父子分块算法（最终)` 的 ParentChildChunker 切块（父块=结构切分1.0，子块=每句）。
    - 幂等：以 chunk_id 为主键 upsert；重复上传同一文档不会产生重复。
    - 图谱用 Cypher MERGE 增量写入（等价 HyKGE 的 merge 语义）。
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    SiliconFlowEmbedder,
    MODULE_DIR,
    load_bm25_corpus,
    load_config,
    load_parents,
    resolve_chroma_dir,
    resolve_embedding_model,
    resolve_graph_path,
    resolve_path,
    save_bm25_corpus,
    save_parents,
    tokenize,
)

CHROMA_BATCH = 2000
CHUNKER_DIR = MODULE_DIR.parent / "pdf分块" / "父子分块算法（最终)"
GRAPH_DDL = [
    "CREATE NODE TABLE IF NOT EXISTS Document(doc_id STRING, title STRING, PRIMARY KEY(doc_id))",
    (
        "CREATE NODE TABLE IF NOT EXISTS Chunk("
        "chunk_id STRING, doc_id STRING, heading_path STRING, block_type STRING, "
        "is_parent BOOLEAN, parent_id STRING, PRIMARY KEY(chunk_id))"
    ),
    "CREATE REL TABLE IF NOT EXISTS CONTAINS(FROM Document TO Chunk)",
    "CREATE REL TABLE IF NOT EXISTS PARENT_OF(FROM Chunk TO Chunk)",
]


def load_chunker():
    if not CHUNKER_DIR.is_dir():
        raise SystemExit(f"未找到分块算法目录：{CHUNKER_DIR}")
    sys.path.insert(0, str(CHUNKER_DIR))
    spec = importlib.util.spec_from_file_location(
        "parent_child_chunker", CHUNKER_DIR / "parent_child_chunker.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["parent_child_chunker"] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.ParentChildChunker()


def block_type_of(record: dict) -> str:
    types = record.get("block_types") or []
    return types[-1] if types else "未知"


def upsert_chunks(index_dir: Path, cfg: dict, doc_id: str, records: list[dict]) -> tuple[int, int]:
    import chromadb

    children = [r for r in records if r.get("parent_id") is not None]
    parents = {r["chunk_id"]: r for r in records if r.get("parent_id") is None}

    # 1) 稠密 upsert
    encoder = SiliconFlowEmbedder(
        resolve_embedding_model(cfg, index_dir),
        cfg["embedding_batch"],
        cfg["embedding_maxlen"],
        api_base=cfg.get("embedding_api_base"),
    )
    texts = [c["content"] for c in children]
    embeddings = encoder.encode(texts, progress=bool(texts)) if texts else []

    client = chromadb.PersistentClient(path=str(resolve_chroma_dir(index_dir)))
    collection = client.get_or_create_collection(
        cfg["chroma_collection"], metadata={"hnsw:space": "cosine"}
    )
    for start in range(0, len(children), CHROMA_BATCH):
        chunk = children[start : start + CHROMA_BATCH]
        collection.upsert(
            ids=[c["chunk_id"] for c in chunk],
            embeddings=embeddings[start : start + CHROMA_BATCH],
            metadatas=[
                {
                    "doc_id": doc_id,
                    "heading_path": c.get("heading_path") or "",
                    "block_type": block_type_of(c),
                    "is_parent": False,
                    "parent_id": c.get("parent_id") or "",
                    "split_strategy": c.get("split_strategy") or "",
                }
                for c in chunk
            ],
            documents=[c["content"] for c in chunk],
        )

    # 2) 父块表
    all_parents = load_parents(index_dir)
    all_parents.update(parents)
    save_parents(index_dir, all_parents)

    # 3) BM25 语料（按 id 去重后追加）
    corpus = load_bm25_corpus(index_dir)
    token_map = dict(zip(corpus["ids"], corpus["tokens"]))
    for c in children:
        token_map[c["chunk_id"]] = tokenize(c["content"])
    save_bm25_corpus(index_dir, {"ids": list(token_map), "tokens": list(token_map.values())})

    # 4) 图谱 MERGE
    import kuzu

    conn = kuzu.Connection(kuzu.Database(str(resolve_graph_path(index_dir))))
    for ddl in GRAPH_DDL:
        conn.execute(ddl)
    conn.execute("BEGIN TRANSACTION")
    conn.execute(
        "MERGE (d:Document {doc_id: $id}) ON CREATE SET d.title = $t",
        parameters={"id": doc_id, "t": doc_id},
    )
    for r in records:
        conn.execute(
            "MERGE (c:Chunk {chunk_id: $id}) ON CREATE SET c.doc_id=$d, c.heading_path=$h, "
            "c.block_type=$b, c.is_parent=$p, c.parent_id=$pid",
            parameters={
                "id": r["chunk_id"],
                "d": doc_id,
                "h": r.get("heading_path") or "",
                "b": block_type_of(r),
                "p": r.get("parent_id") is None,
                "pid": r.get("parent_id") or "",
            },
        )
    for r in records:
        conn.execute(
            "MATCH (d:Document {doc_id: $d}), (c:Chunk {chunk_id: $c}) MERGE (d)-[:CONTAINS]->(c)",
            parameters={"d": doc_id, "c": r["chunk_id"]},
        )
    for c in children:
        conn.execute(
            "MATCH (p:Chunk {chunk_id: $p}), (c:Chunk {chunk_id: $c}) MERGE (p)-[:PARENT_OF]->(c)",
            parameters={"p": c["parent_id"], "c": c["chunk_id"]},
        )
    conn.execute("COMMIT")
    return len(parents), len(children)


def ingest_markdown(
    cfg: dict, index_dir: Path, md_path: Path, chunker=None, doc_id: str | None = None
) -> dict:
    """把一个 Markdown 增量入库，返回统计信息（供 CLI 与 API 复用）。"""
    chunker = chunker or load_chunker()
    doc_id = doc_id or md_path.stem
    records = chunker.split_text(md_path.read_text(encoding="utf-8"), md_path.name)
    parents, children = upsert_chunks(index_dir, cfg, doc_id, records)
    return {"doc_id": doc_id, "parents": parents, "children": children}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", help="要入库的 Markdown 文件")
    args = parser.parse_args()

    cfg = load_config()
    index_dir = resolve_path(cfg, "index_dir")
    index_dir.mkdir(parents=True, exist_ok=True)
    chunker = load_chunker()

    for raw in args.paths:
        md = Path(raw)
        if not md.is_file():
            print(f"[skip] 不存在：{md}")
            continue
        info = ingest_markdown(cfg, index_dir, md, chunker=chunker)
        print(f"[ingest] {md.name}: parents={info['parents']} children={info['children']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
