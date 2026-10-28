# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""pdf检索 · 方案C 公共工具：配置、硅基流动向量/重排 API、分词、路径。

数据流：读取 `pdf分块` 的分块 jsonl → 建 Chroma 稠密索引 + BM25 稀疏索引 + 字符 bigram 倒排 + Kùzu 图谱。
API 模式的稠密向量与可选重排通过硅基流动（SiliconFlow）HTTP API 完成，无需 torch/transformers；
Windows 本地启动可通过可选的 local_encoder 保留本地向量编码。
索引、BM25 语料与父块表仍落在本模块 `index/` 下。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import threading
import time
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = MODULE_DIR / "config.json"
DEFAULT_API_BASE = "https://api.siliconflow.cn/v1"


def _load_env() -> None:
    """加载项目根目录 / 模块目录的 .env；已存在的环境变量优先（容器注入）。"""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    parents = MODULE_DIR.parents
    root = parents[3] if len(parents) > 3 else MODULE_DIR
    candidates = (root / ".env", root / "backend" / ".env", MODULE_DIR / ".env")
    for candidate in candidates:
        if candidate.is_file():
            load_dotenv(candidate, override=False)


_load_env()


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default

DEFAULT_CONFIG = {
    "chunk_source": "../pdf分块/父子分块算法（最终)/output",
    "index_dir": "index",
    "data_dir": "data",
    "uploads_dir": "uploads",
    "embedding_provider": "siliconflow",
    "embedding_api_base": "https://api.siliconflow.cn/v1",
    "embedding_model_id": "BAAI/bge-m3",
    "embedding_batch": 16,
    "embedding_maxlen": 256,
    "chroma_collection": "chunks",
    "topk_dense": 30,
    "topk_sparse": 30,
    "topk_phrase": 30,
    "use_phrase": True,
    "topk_final": 10,
    "rrf_k": 60,
    "use_reranker": False,
    "reranker_model_id": "BAAI/bge-reranker-v2-m3",
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.is_file():
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    cfg["embedding_provider"] = (os.getenv("RAG_EMBEDDING_PROVIDER") or cfg["embedding_provider"]).strip().lower()
    if cfg["embedding_provider"] not in {"local", "siliconflow"}:
        raise ValueError("RAG_EMBEDDING_PROVIDER 必须为 local 或 siliconflow")
    return cfg


def resolve_path(cfg: dict, key: str) -> Path:
    """把 config 里的相对路径解析为模块目录下的绝对路径。"""
    p = Path(cfg[key])
    return p if p.is_absolute() else (MODULE_DIR / p).resolve()


def _ascii_store(target: Path, prefix: str) -> Path:
    """当目标路径非纯 ASCII 时，把嵌入式存储回退到系统临时目录（纯 ASCII）。

    Chroma 与 Kùzu 在 Windows 上都无法在含非 ASCII 字符的路径下正常工作：Chroma 只写
    `chroma.sqlite3` 而不落 `header.bin/data_level0.bin` 等 hnsw 段文件，重开时报
    “Error loading hnsw index”；Kùzu 直接 “Cannot open file”。本项目路径含中文，
    因此在 `index/` 写一个 `.path` 指针，真实数据落在临时目录。
    生产部署可设置 `RAG_STORE_DIR`（纯 ASCII 目录）把 Chroma/Kùzu 固定到可持久化位置。
    """
    override = os.getenv("RAG_STORE_DIR", "").strip()
    if override:
        actual = Path(override) / prefix
        actual.parent.mkdir(parents=True, exist_ok=True)
        (Path(target).parent / f"{prefix}.path").write_text(str(actual), encoding="utf-8")
        return actual
    if os.name != "nt" or str(target).isascii():
        return target
    key = hashlib.sha1(str(target).encode("utf-8")).hexdigest()[:12]
    base = Path(tempfile.gettempdir()) / "mc_rag_store"
    base.mkdir(parents=True, exist_ok=True)
    actual = base / f"{prefix}-{key}"
    (Path(target).parent / f"{prefix}.path").write_text(str(actual), encoding="utf-8")
    return actual


def resolve_chroma_dir(index_dir: Path) -> Path:
    """返回 Chroma 持久化目录（非 ASCII 路径时回退到临时目录）。"""
    return _ascii_store(Path(index_dir) / "chroma", "chroma")


def resolve_graph_path(index_dir: Path) -> Path:
    """返回 Kùzu 图数据库文件路径（非 ASCII 路径时回退到临时目录）。"""
    return _ascii_store(Path(index_dir) / "graph.kuzu", "graph")


# --------------------------------------------------------------------------- #
# 模型发布（领域微调后的热切换）
# --------------------------------------------------------------------------- #
def releases_path(index_dir: Path) -> Path:
    return Path(index_dir) / "releases.json"


def load_releases(index_dir: Path) -> dict:
    path = releases_path(index_dir)
    if not path.is_file():
        return {"active": None, "releases": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_releases(index_dir: Path, data: dict) -> None:
    releases_path(index_dir).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def resolve_embedding_model(cfg: dict, index_dir: Path) -> str:
    """API 模式使用远程模型名；local 模式保留已激活的本地模型发布。"""
    if cfg.get("embedding_provider") == "local":
        releases = load_releases(index_dir)
        active = releases.get("active")
        model_dir = releases.get("releases", {}).get(active, {}).get("model_dir") if active else None
        return model_dir if model_dir and Path(model_dir).is_dir() else cfg["embedding_model_id"]
    return (os.getenv("SILICONFLOW_EMBEDDING_MODEL") or cfg["embedding_model_id"]).strip()


# --------------------------------------------------------------------------- #
# 文本 / 分词
# --------------------------------------------------------------------------- #
def tokenize(text: str) -> list[str]:
    import jieba

    return [t for t in jieba.lcut(text or "") if t.strip()]


def load_parents(index_dir: Path) -> dict:
    path = index_dir / "parents.pkl"
    if not path.is_file():
        return {}
    import pickle

    return pickle.loads(path.read_bytes())


def save_parents(index_dir: Path, parents: dict) -> None:
    import pickle

    (index_dir / "parents.pkl").write_bytes(pickle.dumps(parents))


def load_bm25_corpus(index_dir: Path) -> dict:
    path = index_dir / "bm25_corpus.pkl"
    if not path.is_file():
        return {"ids": [], "tokens": []}
    import pickle

    return pickle.loads(path.read_bytes())


def save_bm25_corpus(index_dir: Path, corpus: dict) -> None:
    import pickle

    (index_dir / "bm25_corpus.pkl").write_bytes(pickle.dumps(corpus))


def load_lexical(index_dir: Path) -> dict | None:
    path = index_dir / "lexical.pkl"
    if not path.is_file():
        return None
    import pickle

    try:
        return pickle.loads(path.read_bytes())
    except (OSError, ValueError, EOFError, pickle.UnpicklingError):
        return None


def save_lexical(index_dir: Path, index: dict) -> None:
    import pickle

    (index_dir / "lexical.pkl").write_bytes(pickle.dumps(index, protocol=4))


# --------------------------------------------------------------------------- #
# 硅基流动 API 客户端（embedding + rerank）
# --------------------------------------------------------------------------- #
class _SiliconFlowClient:
    """共享的重试、鉴权与错误处理；API key 只从环境变量/.env 读取。"""

    def __init__(
        self,
        api_base: str | None = None,
        api_key: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ):
        env_base = os.getenv("SILICONFLOW_BASE_URL") or DEFAULT_API_BASE
        self.api_base = (api_base or env_base).rstrip("/")
        self.api_key = (api_key or os.getenv("SILICONFLOW_API_KEY") or "").strip()
        self.timeout = (
            timeout if timeout is not None else _env_float("SILICONFLOW_TIMEOUT_SECONDS", 60.0)
        )
        self.max_retries = (
            max_retries if max_retries is not None else _env_int("SILICONFLOW_MAX_RETRIES", 4)
        )
        self.max_retries = max(1, self.max_retries)
        self._client = None
        self._lock = threading.Lock()

    def _ensure_client(self):
        if self._client is not None:
            return self._client
        with self._lock:
            if self._client is None:
                if not self.api_key:
                    raise RuntimeError(
                        "未配置 SILICONFLOW_API_KEY（写入项目根目录 .env 或设置环境变量）"
                    )
                import httpx

                self._client = httpx.Client(
                    base_url=self.api_base,
                    timeout=self.timeout,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    # SiliconFlow reaches the public endpoint directly here; the
                    # system proxy is slow/unavailable and causes long timeouts.
                    trust_env=os.getenv("SILICONFLOW_TRUST_ENV", "0").strip().lower()
                    in {"1", "true", "yes", "on"},
                )
            return self._client

    def _post(self, path: str, payload: dict) -> dict:
        import httpx

        client = self._ensure_client()
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = client.post(path, json=payload)
                if response.status_code == 200:
                    return response.json()
                detail = response.text[:500]
                if response.status_code in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                    time.sleep(min(2 ** (attempt - 1), 8))
                    continue
                raise RuntimeError(f"硅基流动 API {path} 返回 {response.status_code}: {detail}")
            except httpx.HTTPError as exc:  # 连接/超时错误可重试
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(min(2 ** (attempt - 1), 8))
                    continue
                break
        raise RuntimeError(f"硅基流动 API 调用失败：{last_error}")


class SiliconFlowEmbedder(_SiliconFlowClient):
    """bge-m3 向量编码（硅基流动 /v1/embeddings），返回 L2 归一化向量。"""

    def __init__(
        self,
        model_id: str = "BAAI/bge-m3",
        batch_size: int = 16,
        max_length: int = 256,
        api_base: str | None = None,
        api_key: str | None = None,
    ):
        super().__init__(api_base=api_base, api_key=api_key)
        self.model_id = model_id
        self.batch_size = max(1, int(batch_size))
        self.max_length = max_length
        self.max_chars = max(1, _env_int("SILICONFLOW_MAX_INPUT_CHARS", 8000))

    def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        data = self._post(
            "/embeddings",
            {"model": self.model_id, "input": batch, "encoding_format": "float"},
        )
        items = data.get("data") or []
        if len(items) != len(batch):
            raise RuntimeError(f"embedding 返回数量不匹配：{len(items)} != {len(batch)}")
        vectors: list[list[float]] = []
        for item in sorted(items, key=lambda row: int(row.get("index", 0))):
            raw = item.get("embedding") or []
            if not raw:
                raise RuntimeError("embedding 返回空向量")
            norm = math.sqrt(sum(float(value) * float(value) for value in raw)) or 1.0
            vectors.append([float(value) / norm for value in raw])
        return vectors

    def encode(
        self, texts: list[str], batch_size: int | None = None, progress: bool = False
    ) -> list[list[float]]:
        if not texts:
            return []
        size = max(1, int(batch_size or self.batch_size))
        prepared = [((text or "").strip() or " ")[: self.max_chars] for text in texts]
        vectors: list[list[float]] = []
        for start in range(0, len(prepared), size):
            vectors.extend(self._embed_batch(prepared[start : start + size]))
            if progress:
                print(
                    f"[api-embed] {min(start + size, len(prepared))}/{len(prepared)}",
                    flush=True,
                )
        return vectors

    def encode_cached(
        self,
        texts: list[str],
        cache_dir: Path,
        chunk: int = 1000,
        progress: bool = True,
    ) -> list[list[float]]:
        """分块编码并逐块落盘缓存，可中断续跑（已完成的块直接读取）。"""
        import numpy as np

        cache_dir = Path(cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)
        # 缓存必须绑定“模型 + 文本内容”；否则切换模型后重建索引会误用旧向量。
        digest = hashlib.sha1()
        digest.update(f"siliconflow:{self.api_base}\x00".encode())
        digest.update(str(self.model_id).encode("utf-8"))
        digest.update(b"\x00")
        digest.update(str(self.max_length).encode("utf-8"))
        for text in texts:
            digest.update(b"\x00")
            digest.update(text.encode("utf-8"))
        version = digest.hexdigest()[:16]
        parts: list[np.ndarray] = []
        total = len(texts)
        for start in range(0, total, chunk):
            size = min(chunk, total - start)
            part_file = cache_dir / f"part_{version}_{start:07d}.npy"
            if part_file.is_file():
                arr = np.load(part_file)
                if arr.shape[0] == size:
                    parts.append(arr)
                    if progress:
                        print(f"[cache] {start + size}/{total} (hit)", flush=True)
                    continue
            arr = np.asarray(self.encode(texts[start : start + size]), dtype="float32")
            np.save(part_file, arr)
            parts.append(arr)
            if progress:
                print(f"[cache] {start + size}/{total}", flush=True)
        return np.vstack(parts).tolist()


class SiliconFlowReranker(_SiliconFlowClient):
    """交叉编码器重排（硅基流动 /v1/rerank，默认 BAAI/bge-reranker-v2-m3）。"""

    def __init__(
        self,
        model_id: str = "BAAI/bge-reranker-v2-m3",
        api_base: str | None = None,
        api_key: str | None = None,
    ):
        super().__init__(api_base=api_base, api_key=api_key)
        self.model_id = model_id
        self.batch_size = max(1, _env_int("SILICONFLOW_RERANK_BATCH", 100))

    def score(self, query: str, docs: list[str]) -> list[float]:
        if not docs:
            return []
        scores = [0.0] * len(docs)
        for start in range(0, len(docs), self.batch_size):
            batch = docs[start : start + self.batch_size]
            data = self._post(
                "/rerank",
                {
                    "model": self.model_id,
                    "query": query,
                    "documents": batch,
                    "top_n": len(batch),
                    "return_documents": False,
                },
            )
            for item in data.get("results") or []:
                index = int(item.get("index", 0))
                if 0 <= index < len(batch):
                    scores[start + index] = float(item.get("relevance_score", 0.0))
        return scores


# 兼容旧 API 导入名；应用和建库入口通过 make_embedder 选择编码方式。
BGEM3Encoder = SiliconFlowEmbedder


def make_embedder(cfg: dict, index_dir: Path):
    """Keep local development usable while API deployments use the SiliconFlow client."""
    model_id = resolve_embedding_model(cfg, index_dir)
    if cfg.get("embedding_provider") == "local":
        from local_encoder import LocalBGEM3Encoder

        return LocalBGEM3Encoder(model_id, cfg.get("local_embedding_batch", min(cfg["embedding_batch"], 16)),
                                cfg["embedding_maxlen"])
    return SiliconFlowEmbedder(model_id, cfg["embedding_batch"], cfg["embedding_maxlen"],
                               api_base=cfg.get("embedding_api_base"))
