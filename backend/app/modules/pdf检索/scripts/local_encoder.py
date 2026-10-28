# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Optional local encoder retained for the Windows development environment."""

import hashlib
import os
import threading
from pathlib import Path


class LocalBGEM3Encoder:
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
