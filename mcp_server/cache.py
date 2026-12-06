"""Response caching, page snapshot persistence, and deterministic Evidence IDs."""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_evidence_id(url: str, extra: str = "") -> str:
    """Generate a deterministic Evidence ID (EV-XXXXXXXX) for a source URL."""
    normalized = f"{url.strip().lower()}|{extra.strip().lower()}"
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:8].upper()
    return f"EV-{digest}"


class ResponseCache:
    """File-backed JSON response cache with TTL and snapshot storage."""

    def __init__(self, cache_dir: str | Path | None = None, ttl_seconds: int | None = None) -> None:
        base = cache_dir or os.getenv("MCP_CACHE_DIR", "./cache")
        self.cache_dir = Path(base)
        self.responses_dir = self.cache_dir / "responses"
        self.snapshots_dir = self.cache_dir / "snapshots"
        self.responses_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = (
            ttl_seconds
            if ttl_seconds is not None
            else int(os.getenv("MCP_CACHE_TTL_SECONDS", "86400"))
        )

    @staticmethod
    def _key_hash(namespace: str, payload: dict[str, Any]) -> str:
        raw = json.dumps({"ns": namespace, "payload": payload}, sort_keys=True, ensure_ascii=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, namespace: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        """Retrieve a non-expired cached entry, or None if missing/expired."""
        path = self.responses_dir / f"{namespace}_{self._key_hash(namespace, payload)}.json"
        if not path.exists():
            return None
        try:
            wrapper = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

        stored_at = float(wrapper.get("stored_at_epoch", 0))
        if (time.time() - stored_at) > self.ttl_seconds:
            return None
        data = wrapper.get("data")
        if isinstance(data, dict):
            return data
        return None

    def set(self, namespace: str, payload: dict[str, Any], data: dict[str, Any]) -> None:
        """Store a JSON-serializable dict in the cache."""
        path = self.responses_dir / f"{namespace}_{self._key_hash(namespace, payload)}.json"
        wrapper = {
            "stored_at_epoch": time.time(),
            "stored_at_utc": utc_now_iso(),
            "namespace": namespace,
            "data": data,
        }
        path.write_text(json.dumps(wrapper, indent=2, ensure_ascii=False), encoding="utf-8")

    def save_snapshot(self, evidence_id: str, url: str, text_content: str) -> tuple[str, str]:
        """Save a timestamped text snapshot to disk and return (path_str, content_sha256)."""
        content_hash = hashlib.sha256(text_content.encode("utf-8")).hexdigest()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        filename = f"{evidence_id}_{stamp}_{content_hash[:8]}.txt"
        snapshot_path = self.snapshots_dir / filename
        header = (
            f"# Evidence ID: {evidence_id}\n"
            f"# URL: {url}\n"
            f"# Captured At (UTC): {utc_now_iso()}\n"
            f"# SHA-256: {content_hash}\n\n"
        )
        snapshot_path.write_text(header + text_content, encoding="utf-8")
        return str(snapshot_path), content_hash
