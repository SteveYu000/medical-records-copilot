# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""pdf检索 · 方案C 公共工具：配置、bge-m3 编码、分词、路径。

数据流：读取 `pdf分块` 的分块 jsonl → 建 Chroma 稠密索引 + BM25 稀疏索引 + 字符 bigram 倒排 + Kùzu 图谱。
所有产物落在本模块 `index/` 下，不依赖任何外部服务。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = MODULE_DIR / "config.json"

DEFAULT_CONFIG = {
    "chunk_source": "../pdf分块/父子分块算法（最终)/output",
    "index_dir": "index",
    "data_dir": "data",
    "uploads_dir": "uploads",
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
    """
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
    """返回当前生效的嵌入模型标识：优先已激活的微调发布，否则用配置里的基座。

    返回值可能是 HuggingFace 模型 id，也可能是本地的微调模型目录路径。
    """
    releases = load_releases(index_dir)
    active = releases.get("active")
    if active:
        entry = releases["releases"].get(active, {})
        model_dir = entry.get("model_dir")
        if model_dir and Path(model_dir).is_dir():
            return model_dir
    return cfg["embedding_model_id"]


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
# bge-m3 编码（transformers + torch CPU，CLS pooling + L2 归一化）
# --------------------------------------------------------------------------- #
class BGEM3Encoder:
    def __init__(
        self,
        model_id: str = "BAAI/bge-m3",
        batch_size: int = 16,
        max_length: int = 256,
        quantize: bool = True,
    ):
        self.model_id = model_id
        self.batch_size = batch_size
        self.max_length = max_length
        self.quantize = quantize
        self._tokenizer = None
        self._model = None
        self._torch = None
        self._lock = threading.Lock()

    def _ensure_loaded(self):
        # 并发首请求可能同时触发加载；必须等全部字段就绪后再返回，
        # 否则另一线程会看到 _model 已赋值但 _torch 仍为 None 而崩溃。
        if self._model is not None and self._torch is not None:
            return self._tokenizer, self._model, self._torch
        with self._lock:
            if self._model is not None and self._torch is not None:
                return self._tokenizer, self._model, self._torch
            return self._load()
    def _load(self):
        import torch
        from huggingface_hub import snapshot_download
        from transformers import AutoModel, AutoTokenizer

        torch.set_num_threads(os.cpu_count() or 4)
        if Path(self.model_id).is_dir():
            local_path = self.model_id  # 微调后的本地模型目录
        else:
            try:
                local_path = snapshot_download(self.model_id, local_files_only=True)
                cached = Path(local_path)
                if not (list(cached.glob("*.safetensors")) or list(cached.glob("pytorch_model*.bin"))):
                    raise FileNotFoundError("模型权重缓存未下载完成")
            except Exception:
                os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
                local_path = snapshot_download(self.model_id, ignore_patterns=["onnx/*", "imgs/*"])
        self._tokenizer = AutoTokenizer.from_pretrained(local_path, local_files_only=True)
        self._model = AutoModel.from_pretrained(local_path, local_files_only=True)
        if self.quantize:
            try:
                self._model = torch.quantization.quantize_dynamic(
                    self._model, {torch.nn.Linear}, dtype=torch.qint8
                )
            except Exception as exc:  # 量化失败则回退到 fp32
                print(f"[bge-m3] quantize skipped: {exc}", flush=True)
        self._model.eval()
        self._torch = torch
        return self._tokenizer, self._model, self._torch

    def encode(self, texts: list[str], batch_size: int | None = None, progress: bool = False) -> list[list[float]]:
        import torch.nn.functional as F

        tokenizer, model, torch = self._ensure_loaded()
        bs = batch_size or self.batch_size
        total = len(texts)
        order = sorted(range(total), key=lambda i: len(texts[i]))
        vectors: list[list[float] | None] = [None] * total
        done = 0
        with torch.inference_mode():
            for start in range(0, total, bs):
                idxs = order[start : start + bs]
                encoded = tokenizer(
                    [texts[i] for i in idxs],
                    padding=True,
                    truncation=True,
                    max_length=self.max_length,
                    return_tensors="pt",
                )
                output = model(**encoded)
                cls_vec = F.normalize(output.last_hidden_state[:, 0], p=2, dim=1)
                for offset, vec in enumerate(cls_vec.cpu().tolist()):
                    vectors[idxs[offset]] = vec
                done = min(start + bs, total)
                if progress:
                    print(f"[bge-m3] {done}/{total}", flush=True)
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
        # 缓存必须绑定“模型 + 文本内容”；否则切换微调模型后重建索引会误用旧向量。
        digest = hashlib.sha1()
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
