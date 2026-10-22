# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""轻量 Redis 缓存（JSON 值 + TTL），用于指南检索等只读结果的复用。

原则：
- 优雅降级：Redis 不可用（或 `CACHE_ENABLED=false`）时全部退化为“未命中”，不影响主流程。
- 失败后有**时间窗退避**：连接失败或读写异常会临时停用缓存若干秒再重试，避免每个请求都等待超时，
  也不会因一次瞬时故障而永久关闭缓存。
- 值以 JSON 存储（decode_responses=True），并对单值大小设上限，避免共享 Redis 内存无界增长。
"""

from __future__ import annotations

import hashlib
import json
import logging
import time

from app.core.config import get_settings

log = logging.getLogger(__name__)

_PREFIX = "mrc"
_BACKOFF_SECONDS = 30.0
_client = None
_retry_after = 0.0


def _get_client():
    global _client, _retry_after
    if not get_settings().cache_enabled:
        return None
    if _client is not None:
        return _client
    if time.monotonic() < _retry_after:
        return None
    try:
        import redis

        client = redis.Redis.from_url(
            get_settings().redis_url,
            decode_responses=True,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
        )
        client.ping()
        _client = client
    except Exception as exc:  # noqa: BLE001 - 缓存不可用不应影响业务
        _degrade(f"连接失败：{exc}")
    return _client


def _degrade(reason: str) -> None:
    """停用缓存一段时间后重试，并丢弃可能已失效的连接。"""
    global _client, _retry_after
    log.warning("Redis 缓存降级 %d 秒（%s）", int(_BACKOFF_SECONDS), reason)
    _client = None
    _retry_after = time.monotonic() + _BACKOFF_SECONDS


def make_key(namespace: str, *parts: object) -> str:
    raw = "|".join(str(part) for part in parts)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()
    return f"{_PREFIX}:{namespace}:{digest}"


def get(namespace: str, *parts: object):
    client = _get_client()
    if client is None:
        return None
    try:
        raw = client.get(make_key(namespace, *parts))
        return json.loads(raw) if raw else None
    except Exception as exc:  # noqa: BLE001
        _degrade(f"读取失败：{exc}")
        return None


def set(namespace: str, value, ttl: int, *parts: object) -> None:
    client = _get_client()
    if client is None:
        return
    try:
        payload = json.dumps(value, ensure_ascii=False)
        if len(payload.encode("utf-8")) > get_settings().cache_max_value_bytes:
            log.warning("缓存值超过上限 %d 字节，跳过写入", get_settings().cache_max_value_bytes)
            return
        client.set(make_key(namespace, *parts), payload, ex=max(1, int(ttl)))
    except Exception as exc:  # noqa: BLE001
        _degrade(f"写入失败：{exc}")


def clear(namespace: str) -> int:
    client = _get_client()
    if client is None:
        return 0
    try:
        removed = 0
        for key in client.scan_iter(match=f"{_PREFIX}:{namespace}:*", count=200):
            client.delete(key)
            removed += 1
        return removed
    except Exception as exc:  # noqa: BLE001
        _degrade(f"清理失败：{exc}")
        return 0


def reset() -> None:
    """测试用：清除连接缓存与退避状态。"""
    global _client, _retry_after
    _client = None
    _retry_after = 0.0
