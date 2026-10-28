# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""方案C 建库：读取 pdf分块 的 jsonl → Chroma 稠密索引 + BM25 语料 + Kùzu 图谱。

用法：
    python scripts/build_index.py

产物（全部在 `index/` 下）：
    chroma/          Chroma 持久化集合（子块向量，可 upsert/过滤）
    bm25_corpus.pkl  BM25 语料（子块分词；检索时重建 BM25Okapi）
    lexical.pkl      字符 bigram 倒排（精确短语召回）
    parents.pkl      父块表 chunk_id -> {content, heading_path, ...}
    graph.kuzu       Kùzu 嵌入式图（Document/Chunk + CONTAINS/PARENT_OF）
    manifest.json    建库统计
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    SiliconFlowEmbedder,
    load_config,
    resolve_chroma_dir,
    resolve_embedding_model,
    resolve_graph_path,
    resolve_path,
    save_bm25_corpus,
    save_lexical,
    save_parents,
    tokenize,
)
from lexical import build as build_lexical  # noqa: E402

CHROMA_BATCH = 2000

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


def read_chunks(chunk_source: Path, only: list[str] | None = None, limit: int | None = None):
    children: list[dict] = []
    parents: dict[str, dict] = {}
    doc_ids: list[str] = []
    files = sorted(chunk_source.glob("*.jsonl"))
    if only:
        files = [f for f in files if any(tok in f.stem for tok in only)]
    if not files:
        raise SystemExit(f"未在 {chunk_source} 找到匹配的 *.jsonl")
    for f in files:
        doc_id = f.stem
        doc_ids.append(doc_id)
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            record["_doc_id"] = doc_id
            if record.get("parent_id") is None:
                parents[record["chunk_id"]] = record
            else:
                children.append(record)
    return children, parents, doc_ids


def block_type_of(record: dict) -> str:
    types = record.get("block_types") or []
    return types[-1] if types else "未知"


def build_chroma(index_dir: Path, cfg: dict, children: list[dict]) -> None:
    import chromadb

    # 整目录重建：Chroma 的 delete_collection 会遗留旧的 hnsw 段文件，
    # 残留段与新 collection 混用会导致加载 hnsw index 失败；直接清空更可靠。
    # 非 ASCII 路径下 Chroma 无法落 hnsw 段文件，故用 ASCII 存储目录。
    chroma_dir = resolve_chroma_dir(index_dir)
    if chroma_dir.exists():
        shutil.rmtree(chroma_dir, ignore_errors=True)
    client = chromadb.PersistentClient(path=str(chroma_dir))
    name = cfg["chroma_collection"]
    collection = client.create_collection(name, metadata={"hnsw:space": "cosine"})

    encoder = SiliconFlowEmbedder(
        resolve_embedding_model(cfg, index_dir),
        cfg["embedding_batch"],
        cfg["embedding_maxlen"],
        api_base=cfg.get("embedding_api_base"),
    )
    texts = [c["content"] for c in children]
    embeddings = encoder.encode_cached(texts, index_dir / "emb_cache", chunk=1000, progress=True)

    for start in range(0, len(children), CHROMA_BATCH):
        chunk = children[start : start + CHROMA_BATCH]
        collection.add(
            ids=[c["chunk_id"] for c in chunk],
            embeddings=embeddings[start : start + CHROMA_BATCH],
            metadatas=[
                {
                    "doc_id": c["_doc_id"],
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
        print(f"[chroma] +{min(start + CHROMA_BATCH, len(children))}/{len(children)}")


def build_graph(index_dir: Path, children: list[dict], parents: dict, doc_ids: list[str]) -> Path:
    import kuzu

    graph_path = resolve_graph_path(index_dir)
    if graph_path.exists():
        if graph_path.is_dir():
            shutil.rmtree(graph_path)
        else:
            graph_path.unlink()
    conn = kuzu.Connection(kuzu.Database(str(graph_path)))
    for ddl in GRAPH_DDL:
        conn.execute(ddl)

    records = list(parents.values()) + children
    conn.execute("BEGIN TRANSACTION")
    for doc_id in doc_ids:
        conn.execute(
            "CREATE (:Document {doc_id: $id, title: $t})",
            parameters={"id": doc_id, "t": doc_id},
        )
    for r in records:
        conn.execute(
            "CREATE (:Chunk {chunk_id: $id, doc_id: $d, heading_path: $h, block_type: $b, "
            "is_parent: $p, parent_id: $pid})",
            parameters={
                "id": r["chunk_id"],
                "d": r["_doc_id"],
                "h": r.get("heading_path") or "",
                "b": block_type_of(r),
                "p": r.get("parent_id") is None,
                "pid": r.get("parent_id") or "",
            },
        )
    for r in records:
        conn.execute(
            "MATCH (d:Document {doc_id: $d}), (c:Chunk {chunk_id: $c}) CREATE (d)-[:CONTAINS]->(c)",
            parameters={"d": r["_doc_id"], "c": r["chunk_id"]},
        )
    for c in children:
        conn.execute(
            "MATCH (p:Chunk {chunk_id: $p}), (c:Chunk {chunk_id: $c}) CREATE (p)-[:PARENT_OF]->(c)",
            parameters={"p": c["parent_id"], "c": c["chunk_id"]},
        )
    conn.execute("COMMIT")
    return graph_path


def main() -> int:
    cfg = load_config()
    chunk_source = resolve_path(cfg, "chunk_source")
    index_dir = resolve_path(cfg, "index_dir")
    index_dir.mkdir(parents=True, exist_ok=True)

    children, parents, doc_ids = read_chunks(chunk_source)
    print(f"[read] docs={len(doc_ids)} parents={len(parents)} children={len(children)}")

    lexical = build_lexical(children)
    save_lexical(index_dir, lexical)
    print(f"[lexical] chunks={len(lexical['ids'])} grams={len(lexical['postings'])}")

    build_chroma(index_dir, cfg, children)

    save_parents(index_dir, parents)
    save_bm25_corpus(
        index_dir,
        {"ids": [c["chunk_id"] for c in children], "tokens": [tokenize(c["content"]) for c in children]},
    )

    graph_path = build_graph(index_dir, children, parents, doc_ids)

    manifest = {
        "chunk_source": str(chunk_source),
        "embedding_model": resolve_embedding_model(cfg, index_dir),
        "docs": len(doc_ids),
        "parents": len(parents),
        "children": len(children),
        "lexical_grams": len(lexical["postings"]),
        "graph_db": str(graph_path),
    }
    (index_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[done] {json.dumps(manifest, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
