# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""方案C 检索：Chroma 稠密 + BM25 稀疏 → RRF 融合 → 父块回溯（重排可选）。

既可作为 CLI 运行，也可被 api.py 复用（load_resources / run_search）。

用法：
    python scripts/search.py "脑膜瘤的影像学表现" [--topk 10] [--doc data]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    BGEM3Encoder,
    load_bm25_corpus,
    load_config,
    load_lexical,
    load_parents,
    resolve_chroma_dir,
    resolve_embedding_model,
    resolve_path,
    tokenize,
)
from lexical import search as phrase_search  # noqa: E402


def build_bm25(index_dir: Path):
    from rank_bm25 import BM25Okapi

    corpus = load_bm25_corpus(index_dir)
    if not corpus["ids"]:
        raise SystemExit("BM25 语料为空，请先运行 build_index.py")
    return BM25Okapi(corpus["tokens"]), corpus["ids"]


def dense_hits(collection, qvec, topk: int) -> list[str]:
    res = collection.query(query_embeddings=[qvec], n_results=topk)
    return res["ids"][0] if res["ids"] else []


def sparse_hits(bm25, ids: list[str], query: str, topk: int) -> list[str]:
    scores = bm25.get_scores(tokenize(query))
    order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:topk]
    return [ids[i] for i in order if scores[i] > 0]


def rrf_fuse(rank_lists: list[list[str]], k: int = 60) -> list[str]:
    scores: dict[str, float] = {}
    for ranks in rank_lists:
        for rank, item in enumerate(ranks):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores, key=lambda x: scores[x], reverse=True)


class Reranker:
    """可选交叉编码器重排（bge-reranker-v2-m3）。仅当 config.use_reranker=true 时使用。"""

    def __init__(self, model_id: str):
        import os

        import torch
        from huggingface_hub import snapshot_download
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self._torch = torch
        torch.set_num_threads(os.cpu_count() or 4)
        if Path(model_id).is_dir():
            local = model_id
        else:
            try:
                local = snapshot_download(model_id, local_files_only=True)
            except Exception:
                os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
                local = snapshot_download(model_id)
        self._tok = AutoTokenizer.from_pretrained(local, local_files_only=True)
        self._model = AutoModelForSequenceClassification.from_pretrained(local, local_files_only=True)
        self._model.eval()

    def score(self, query: str, docs: list[str]) -> list[float]:
        out: list[float] = []
        with self._torch.inference_mode():
            for doc in docs:
                enc = self._tok(query, doc, truncation=True, max_length=512, return_tensors="pt")
                logits = self._model(**enc).logits.view(-1)
                out.append(float(logits[0]))
        return out


class SearchResources:
    """一次性加载并复用检索所需资源（避免每个请求重复加载模型）。"""

    def __init__(self, cfg: dict, index_dir: Path):
        import chromadb

        self.cfg = cfg
        self.index_dir = index_dir
        self.model_id = resolve_embedding_model(cfg, index_dir)
        self.collection = chromadb.PersistentClient(
            path=str(resolve_chroma_dir(index_dir))
        ).get_collection(cfg["chroma_collection"])
        self.encoder = BGEM3Encoder(self.model_id, cfg["embedding_batch"], cfg["embedding_maxlen"])
        self.bm25, self.bm25_ids = build_bm25(index_dir)
        self.parents = load_parents(index_dir)
        self.lexical = load_lexical(index_dir)
        self._reranker = None

    def rerank(self, query: str, docs: list[str]) -> list[float]:
        if self._reranker is None:
            self._reranker = Reranker(self.cfg["reranker_model_id"])
        return self._reranker.score(query, docs)


def _hydrate(
    resources: SearchResources,
    query: str,
    candidates: list[str],
    query_vector,
    topk: int | None,
    min_score: float | None,
) -> list[dict]:
    """把 RRF 候选兑现为带父块的回包；单查询与批量查询共用。"""
    import numpy as np

    cfg = resources.cfg
    fetched = resources.collection.get(ids=candidates, include=["documents", "metadatas", "embeddings"])
    embeddings = fetched.get("embeddings")
    query_vector = np.asarray(query_vector, dtype="float32")
    by_id: dict[str, dict] = {}
    for index, cid in enumerate(fetched["ids"]):
        vector = embeddings[index] if embeddings is not None else None
        score = float(np.dot(np.asarray(vector, dtype="float32"), query_vector)) if vector is not None else None
        by_id[cid] = {"content": fetched["documents"][index], "meta": fetched["metadatas"][index], "score": score}

    if cfg["use_reranker"]:
        scores = resources.rerank(query, [by_id[c]["content"] for c in candidates])
        order = sorted(range(len(candidates)), key=lambda i: scores[i], reverse=True)
        candidates = [candidates[i] for i in order]

    topk = topk or cfg["topk_final"]
    results = []
    for cid in candidates:
        entry = by_id.get(cid)
        if entry is None:
            continue
        # 相似度阈值：低于阈值的命中直接丢弃（全部丢弃时由上层触发二段检索/「不知道」）。
        if min_score is not None and entry["score"] is not None and entry["score"] < min_score:
            continue
        parent_id = entry["meta"].get("parent_id") or None
        parent = resources.parents.get(parent_id, {}) if parent_id else {}
        results.append(
            {
                "rank": len(results),
                "chunk_id": cid,
                "doc_id": entry["meta"].get("doc_id"),
                "heading_path": entry["meta"].get("heading_path"),
                "block_type": entry["meta"].get("block_type"),
                "content": entry["content"],
                "score": round(entry["score"], 4) if entry["score"] is not None else None,
                "parent_id": parent_id,
                "parent_content": parent.get("content", ""),
            }
        )
        if len(results) >= topk:
            break
    return results


def run_search(
    resources: SearchResources,
    query: str,
    topk: int | None = None,
    doc: str | None = None,
    min_score: float | None = None,
) -> list[dict]:
    cfg = resources.cfg
    qvec = resources.encoder.encode([query])[0]
    d_hits = dense_hits(resources.collection, qvec, cfg["topk_dense"])
    s_hits = sparse_hits(resources.bm25, resources.bm25_ids, query, cfg["topk_sparse"])
    p_hits = (phrase_search(resources.lexical, query, cfg.get("topk_phrase", 30))
              if cfg.get("use_phrase", True) else [])
    fused = rrf_fuse([d_hits, s_hits, p_hits], cfg["rrf_k"])
    if doc:
        allowed = set(resources.collection.get(where={"doc_id": doc})["ids"])
        fused = [i for i in fused if i in allowed]
    candidates = fused[: max(cfg["topk_dense"], cfg["topk_final"] * 3)]
    if not candidates:
        return []
    return _hydrate(resources, query, candidates, qvec, topk, min_score)


def run_search_many(
    resources: SearchResources,
    queries: list[str],
    topk: int | None = None,
    doc: str | None = None,
    min_score: float | None = None,
) -> list[dict]:
    """批量召回：一次编码、一次 Chroma 多 query，避免多次 HTTP/模型调用。"""
    cleaned = [query for query in queries if query and query.strip()]
    if not cleaned:
        return []
    cfg = resources.cfg
    collection = resources.collection
    qvecs = resources.encoder.encode(cleaned)
    dense_lists = collection.query(query_embeddings=qvecs, n_results=cfg["topk_dense"]).get("ids") or []
    allowed = None
    if doc:
        allowed = set(collection.get(where={"doc_id": doc})["ids"])
    payloads = []
    for index, query in enumerate(cleaned):
        d_hits = dense_lists[index] if index < len(dense_lists) else []
        s_hits = sparse_hits(resources.bm25, resources.bm25_ids, query, cfg["topk_sparse"])
        p_hits = (phrase_search(resources.lexical, query, cfg.get("topk_phrase", 30))
                  if cfg.get("use_phrase", True) else [])
        fused = rrf_fuse([d_hits, s_hits, p_hits], cfg["rrf_k"])
        if allowed is not None:
            fused = [item for item in fused if item in allowed]
        candidates = fused[: max(cfg["topk_dense"], cfg["topk_final"] * 3)]
        results = (_hydrate(resources, query, candidates, qvecs[index], topk, min_score)
                   if candidates else [])
        payloads.append({"query": query, "count": len(results), "results": results})
    return payloads


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("query")
    parser.add_argument("--topk", type=int, default=None)
    parser.add_argument("--doc", default=None, help="按来源文档过滤 doc_id")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()

    cfg = load_config()
    index_dir = resolve_path(cfg, "index_dir")
    resources = SearchResources(cfg, index_dir)
    print(f"embedding_model: {resources.model_id}", file=sys.stderr)
    results = run_search(resources, args.query, args.topk, args.doc)

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print(f"query: {args.query}\n命中 {len(results)} 条：\n")
        for r in results:
            head = f"[{r['rank']}] {r['doc_id']} | {r['heading_path'] or '(无标题)'} | {r['block_type']}"
            print(head)
            print(f"    子块: {r['content'][:120]}")
            if r["parent_content"]:
                print(f"    父块: {r['parent_content'][:120]}")
            print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
