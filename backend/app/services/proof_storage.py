"""Filesystem-backed proof-of-delivery storage.

Stores proof bytes (photo/signature) outside the database and keeps metadata
in a JSON sidecar so no DB migration is required. The DB only holds an opaque
``proof:<type>:<proof_id>`` reference (see delivery_tracking.complete_delivery).

Configuration:
    SOFRA_PROOF_STORAGE_ROOT  directory for proof files (default ./data/proofs)
    SOFRA_PROOF_RETENTION_DAYS  retention window in days (default 90)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_ROOT = os.getenv("SOFRA_PROOF_STORAGE_ROOT", "./data/proofs")
RETENTION_DAYS = int(os.getenv("SOFRA_PROOF_RETENTION_DAYS", "90"))


def _root() -> Path:
    p = Path(DEFAULT_ROOT)
    p.mkdir(parents=True, exist_ok=True)
    return p


_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def detect_mime(data: bytes) -> str | None:
    """Best-effort MIME detection from file magic bytes."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


def validate_proof_bytes(mime_type: str, data: bytes) -> None:
    if mime_type not in ALLOWED_MIME_TYPES:
        raise ValueError("Unsupported mime type")
    if len(data) == 0 or len(data) > 5 * 1024 * 1024:
        raise ValueError("Proof size must be between 1 byte and 5 MiB")
    detected = detect_mime(data)
    if detected is not None and detected != mime_type:
        raise ValueError("MIME/content mismatch")


def _validate_proof_id(proof_id: str) -> None:
    if not isinstance(proof_id, str) or _UUID_RE.fullmatch(proof_id) is None:
        raise ValueError("Invalid proof_id")


def _safe_storage_key(storage_key: Any) -> str | None:
    if not isinstance(storage_key, str):
        return None
    if "/" in storage_key or "\\" in storage_key:
        return None
    stem = storage_key.split(".", 1)[0]
    if _UUID_RE.fullmatch(stem) is None:
        return None
    return storage_key


def _meta_path(proof_id: str) -> Path:
    _validate_proof_id(proof_id)
    return _root() / f"{proof_id}.json"


def _data_path(proof_id: str, ext: str) -> Path:
    return _root() / f"{proof_id}{ext}"


def _ext_for_mime(mime: str) -> str:
    mapping = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
    }
    return mapping.get(mime, ".bin")


def store_proof(
    *,
    order_id: str,
    courier_id: str,
    proof_type: str,
    data: bytes,
    mime_type: str = "application/octet-stream",
) -> str:
    """Persist proof bytes and metadata. Returns an opaque proof_id."""
    validate_proof_bytes(mime_type, data)
    proof_id = str(uuid.uuid4())
    ext = _ext_for_mime(mime_type)
    data_path = _data_path(proof_id, ext)
    data_path.write_bytes(data)
    meta = {
        "proof_id": proof_id,
        "order_id": order_id,
        "courier_id": courier_id,
        "proof_type": proof_type,
        "mime_type": mime_type,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "storage_key": data_path.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "retention_until": (
            datetime.now(timezone.utc) + timedelta(days=RETENTION_DAYS)
        ).isoformat(),
        "deleted_at": None,
    }
    _meta_path(proof_id).write_text(json.dumps(meta), encoding="utf-8")
    return proof_id


def get_proof(proof_id: str) -> tuple[bytes, dict[str, Any]] | None:
    try:
        _validate_proof_id(proof_id)
    except ValueError:
        return None
    meta_path = _meta_path(proof_id)
    if not meta_path.exists():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if meta.get("deleted_at"):
        return None
    storage_key = _safe_storage_key(meta.get("storage_key"))
    if storage_key is None:
        return None
    data_path = _root() / storage_key
    try:
        data_path.resolve().relative_to(_root().resolve())
    except (OSError, ValueError):
        return None
    if not data_path.exists() or not data_path.is_file():
        return None
    try:
        return data_path.read_bytes(), meta
    except OSError:
        return None


def soft_delete(proof_id: str) -> bool:
    try:
        _validate_proof_id(proof_id)
    except ValueError:
        return False
    meta_path = _meta_path(proof_id)
    if not meta_path.exists():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    meta["deleted_at"] = datetime.now(timezone.utc).isoformat()
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return True


def cleanup_expired() -> int:
    """Remove expired proofs (files + metadata). Returns count removed."""
    removed = 0
    now = datetime.now(timezone.utc)
    for meta_path in _root().glob("*.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        retention = meta.get("retention_until")
        if not retention:
            continue
        try:
            if datetime.fromisoformat(retention) > now:
                continue
        except ValueError:
            continue
        storage_key = _safe_storage_key(meta.get("storage_key"))
        if storage_key is not None:
            data_path = _root() / storage_key
            try:
                data_path.resolve().relative_to(_root().resolve())
                if data_path.exists() and data_path.is_file():
                    data_path.unlink()
            except (OSError, ValueError):
                pass
        try:
            meta_path.unlink()
            removed += 1
        except OSError:
            pass
    return removed

