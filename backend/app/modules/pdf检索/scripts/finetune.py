# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""方案 C/D：领域微调闭环（构造样本 → 微调嵌入 → 评估 → 发布/回滚）。

注意：本脚本是 `end-debug` 本地模型流程的保留实现，需要自行安装 torch/transformers；
`end-api` 的 HTTP 服务使用硅基流动 API，微调/发布接口已关闭（返回 501）。

流程：
    1. 从 `pdf分块` 的子块构造 (query, positive) 训练对：query=子块所属小节标题，positive=子块正文。
    2. 用 transformers + torch 直接做对比学习（in-batch negatives，等价 MultipleNegativesRankingLoss），
       编码方式与 common.BGEM3Encoder 一致（CLS pooling + L2 归一化），CPU 即可跑。
    3. 在留出集上评估 recall@k（基座 vs 微调后）。
    4. 保存模型（HF 格式）到 `index/models/<version>/`，登记到 `index/releases.json`；
       用 `--activate` 激活（**激活后需重建索引**，因为库里向量是用旧模型编码的）。

用法：
    python scripts/finetune.py --smoke                      # 冒烟：极少样本、1 步、不保存
    python scripts/finetune.py --max-pairs 2000 --max-steps 50 --register
    python scripts/finetune.py --list
    python scripts/finetune.py --rollback previous
    python scripts/finetune.py --activate <version>         # 需随后 build_index.py 重建
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    load_config,
    load_releases,
    resolve_embedding_model,
    resolve_path,
    save_releases,
)

NUM_PREFIX = re.compile(r"^\s*(?:[（(][一二三四五六七八九十\d]+[)）]|[一二三四五六七八九十]+、|\d+[.、])\s*")


def leaf_title(heading_path: str) -> str:
    if not heading_path:
        return ""
    parts = re.split(r"\s*[>/]\s*", heading_path.strip())
    leaf = parts[-1].strip()
    return NUM_PREFIX.sub("", leaf).strip()


def load_children(chunk_source: Path) -> list[dict]:
    from build_index import read_chunks

    children, _parents, _doc_ids = read_chunks(chunk_source)
    return children


def build_pairs(children: list[dict], limit: int | None, seed: int = 0) -> list[dict]:
    pairs = []
    for c in children:
        content = (c.get("content") or "").strip()
        query = leaf_title(c.get("heading_path") or "")
        if len(query) < 3 or len(content) < 8:
            continue
        pairs.append({"query": query, "positive": content, "doc_id": c.get("_doc_id")})
    random.Random(seed).shuffle(pairs)
    return pairs[:limit] if limit else pairs


# --------------------------------------------------------------------------- #
# 模型加载 / 编码（与 common.BGEM3Encoder 的 CLS+归一化一致）
# --------------------------------------------------------------------------- #
def _resolve_local(model_id: str) -> str:
    if Path(model_id).is_dir():
        return model_id
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    try:
        from huggingface_hub import snapshot_download

        return snapshot_download(model_id, local_files_only=True)
    except Exception:
        os.environ.pop("HF_HUB_OFFLINE", None)
        os.environ.pop("TRANSFORMERS_OFFLINE", None)
        return model_id


def _load_base(model_id: str, max_length: int):
    import torch
    from transformers import AutoModel, AutoTokenizer

    torch.set_num_threads(os.cpu_count() or 4)
    local = _resolve_local(model_id)
    tokenizer = AutoTokenizer.from_pretrained(local, local_files_only=True)
    model = AutoModel.from_pretrained(local, local_files_only=True)
    return tokenizer, model, torch


def encode_texts(model, tokenizer, torch, texts: list[str], max_length: int, batch_size: int):
    import numpy as np
    import torch.nn.functional as F

    model.eval()
    out = []
    with torch.inference_mode():
        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            enc = tokenizer(batch, padding=True, truncation=True, max_length=max_length, return_tensors="pt")
            vec = F.normalize(model(**enc).last_hidden_state[:, 0], p=2, dim=1)
            out.append(vec.cpu().numpy())
    model.train()
    return np.vstack(out) if out else np.zeros((0, 1), dtype="float32")


def recall_at_k(model, tokenizer, torch, pairs: list[dict], k: int, max_length: int, batch_size: int) -> float:
    import numpy as np

    if not pairs:
        return 0.0
    queries = encode_texts(model, tokenizer, torch, [p["query"] for p in pairs], max_length, batch_size)
    corpus = encode_texts(model, tokenizer, torch, [p["positive"] for p in pairs], max_length, batch_size)
    sims = queries @ corpus.T
    hits = 0
    for i in range(len(pairs)):
        if i in np.argsort(-sims[i])[:k]:
            hits += 1
    return hits / len(pairs)


def finetune(
    base_model: str,
    pairs: list[dict],
    out_dir: Path,
    *,
    max_steps: int,
    epochs: int,
    batch_size: int,
    lr: float,
    max_length: int,
    save: bool,
    eval_pairs: list[dict] | None = None,
    eval_k: int = 10,
    warmup_steps: int = 0,
) -> tuple[dict, dict]:
    import torch
    import torch.nn.functional as F

    tokenizer, model, torch = _load_base(base_model, max_length)
    baseline = (
        recall_at_k(model, tokenizer, torch, eval_pairs, eval_k, max_length, batch_size)
        if eval_pairs
        else None
    )
    print(f"baseline recall@{eval_k}: {baseline}", flush=True)

    total_steps = max_steps if max_steps > 0 else max(1, math.ceil(len(pairs) / batch_size) * epochs)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr)
    warmup = min(max(0, warmup_steps), max(0, total_steps - 1))

    def _lr_scale(step: int) -> float:
        if warmup and step < warmup:
            return (step + 1) / warmup
        progress = (step - warmup) / max(1, total_steps - warmup)
        return 0.5 * (1 + math.cos(math.pi * min(1.0, progress)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, _lr_scale)
    model.train()

    rng = random.Random(42)
    t0 = time.time()
    for step in range(total_steps):
        batch = rng.sample(pairs, min(batch_size, len(pairs)))
        q = tokenizer([p["query"] for p in batch], padding=True, truncation=True, max_length=max_length, return_tensors="pt")
        d = tokenizer([p["positive"] for p in batch], padding=True, truncation=True, max_length=max_length, return_tensors="pt")
        qv = F.normalize(model(**q).last_hidden_state[:, 0], p=2, dim=1)
        dv = F.normalize(model(**d).last_hidden_state[:, 0], p=2, dim=1)
        logits = qv @ dv.T / 0.02  # in-batch negatives, 温度 0.02
        labels = torch.arange(len(batch))
        loss = F.cross_entropy(logits, labels)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        scheduler.step()
        if (step + 1) % 5 == 0 or step == 0 or step + 1 == total_steps:
            print(f"step {step + 1}/{total_steps} loss={loss.item():.4f} ({time.time() - t0:.0f}s)", flush=True)

    metrics: dict = {}
    if eval_pairs:
        finetuned = recall_at_k(model, tokenizer, torch, eval_pairs, eval_k, max_length, batch_size)
        metrics = {
            f"baseline_recall@{eval_k}": round(baseline, 4),
            f"finetuned_recall@{eval_k}": round(finetuned, 4),
        }
    if save:
        out_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(out_dir))
        tokenizer.save_pretrained(str(out_dir))
    model_config = {"out_dir": str(out_dir), "steps": total_steps, "base_model": base_model, "warmup_steps": warmup}
    return model_config, metrics


def register_release(
    index_dir: Path, version: str, out_dir: Path, base_model: str, pairs: int, metrics: dict, activate: bool
) -> None:
    data = load_releases(index_dir)
    for entry in data["releases"].values():
        if entry.get("status") == "active":
            entry["status"] = "released"
    data["releases"][version] = {
        "model_dir": str(out_dir),
        "base_model": base_model,
        "pairs": pairs,
        "metrics": metrics,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": "active" if activate else "candidate",
        "needs_reindex": True,
    }
    if activate:
        data["active"] = version
    save_releases(index_dir, data)


def cmd_list(index_dir: Path) -> int:
    data = load_releases(index_dir)
    print(f"active: {data.get('active')}")
    for version, entry in data["releases"].items():
        print(f"  - {version}: {entry.get('status')}  metrics={entry.get('metrics')}  dir={entry.get('model_dir')}")
    return 0


def cmd_activate(index_dir: Path, version: str) -> int:
    data = load_releases(index_dir)
    if version not in data["releases"]:
        raise SystemExit(f"未知版本：{version}")
    for entry in data["releases"].values():
        if entry.get("status") == "active":
            entry["status"] = "released"
    data["releases"][version]["status"] = "active"
    data["releases"][version]["needs_reindex"] = True
    data["active"] = version
    save_releases(index_dir, data)
    print(f"已激活 {version}。注意：库里向量仍由旧模型编码，请运行 build_index.py 重建后再检索。")
    return 0


def cmd_rollback(index_dir: Path, target: str) -> int:
    data = load_releases(index_dir)
    versions = list(data["releases"])
    if not versions:
        raise SystemExit("没有任何发布版本")
    if target == "previous":
        if len(versions) < 2:
            raise SystemExit("只有一个版本，无法回滚")
        target = versions[-2]
    return cmd_activate(index_dir, target)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-model", default=None, help="基座模型（默认取配置/当前生效模型）")
    parser.add_argument("--max-pairs", type=int, default=2000)
    parser.add_argument("--eval-pairs", type=int, default=200)
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--max-steps", type=int, default=0, help=">0 时覆盖 epochs")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--warmup-steps", type=int, default=10)
    parser.add_argument("--max-length", type=int, default=128)
    parser.add_argument("--version", default=None)
    parser.add_argument("--register", action="store_true", help="登记发布（不激活）")
    parser.add_argument("--activate", action="store_true", help="登记并激活本次微调")
    parser.add_argument("--activate-version", default=None, help="激活已有的某个版本")
    parser.add_argument("--smoke", action="store_true", help="冒烟：极少样本、1 步、不保存")
    parser.add_argument("--no-save", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--rollback", default=None)
    args = parser.parse_args()

    cfg = load_config()
    index_dir = resolve_path(cfg, "index_dir")

    if args.list:
        return cmd_list(index_dir)
    if args.rollback:
        return cmd_rollback(index_dir, args.rollback)
    if args.activate_version:
        return cmd_activate(index_dir, args.activate_version)

    base_model = args.base_model or resolve_embedding_model(cfg, index_dir)
    chunk_source = resolve_path(cfg, "chunk_source")

    if args.smoke:
        args.max_pairs, args.max_steps, args.eval_pairs, args.batch_size = 64, 1, 32, 2
        args.no_save = True

    children = load_children(chunk_source)
    all_pairs = build_pairs(children, None)
    eval_pool = all_pairs[: args.eval_pairs]
    eval_set = {p["positive"] for p in eval_pool}
    train_pool = [p for p in build_pairs(children, args.max_pairs, seed=1) if p["positive"] not in eval_set] or all_pairs[
        : args.max_pairs
    ]

    version = args.version or datetime.now().strftime("ft%Y%m%d-%H%M%S")
    out_dir = index_dir / "models" / version

    print(f"base_model={base_model}")
    print(f"pairs: train={len(train_pool)} eval={len(eval_pool)} -> {out_dir}")
    _cfg_out, metrics = finetune(
        base_model,
        train_pool,
        out_dir,
        max_steps=args.max_steps,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        max_length=args.max_length,
        save=not args.no_save,
        eval_pairs=eval_pool,
        eval_k=10,
        warmup_steps=args.warmup_steps,
    )
    print(f"metrics: {metrics}")

    if args.register or args.activate:
        if args.no_save:
            raise SystemExit("--no-save 与 --register/--activate 互斥")
        register_release(index_dir, version, out_dir, base_model, len(train_pool), metrics, args.activate)
        print(f"registered release: {version} (active={args.activate})")
        if args.activate:
            print("请运行 build_index.py 重建索引后再检索。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
