"""Verify SOFRA PostgreSQL backups and prune them under a retention policy.

The companion script ``backup_database.py`` writes a ``.dump`` file plus a
``.manifest.json`` containing its size and SHA256.  This module owns the two
things an operator needs afterwards:

``verify``
    Prove the archive is still byte-for-byte the one that was written.

``prune``
    Delete only backups that are *both* older than the retention window and
    beyond the minimum keep count, and only when their manifest still matches.
    Pruning is a dry run unless ``--apply`` is passed.

Nothing here touches PostgreSQL, so it is safe to run at any time.  A backup
that fails verification is never deleted: it is reported and kept.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

DUMP_GLOB = "sofra-*.dump"
MANIFEST_SUFFIX = ".manifest.json"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class VerificationResult:
    dump: Path
    ok: bool
    reason: str = ""
    manifest: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "dump": self.dump.name,
            "ok": self.ok,
            "reason": self.reason,
            "created_at": self.manifest.get("created_at"),
        }


def manifest_path_for(dump: Path) -> Path:
    return dump.with_name(dump.name[: -len(".dump")] + MANIFEST_SUFFIX)


def verify_backup(dump: Path) -> VerificationResult:
    """Check existence, size and SHA256 against the manifest."""
    if not dump.is_file() or dump.is_symlink():
        return VerificationResult(dump, False, "dump file missing or not a regular file")
    manifest_path = manifest_path_for(dump)
    if not manifest_path.is_file():
        return VerificationResult(dump, False, "manifest missing")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return VerificationResult(dump, False, f"manifest unreadable: {exc}")
    if manifest.get("dump_file") != dump.name:
        return VerificationResult(dump, False, "manifest describes another file")
    if manifest.get("bytes") != dump.stat().st_size:
        return VerificationResult(dump, False, "size does not match the manifest")
    expected = str(manifest.get("sha256", "")).lower()
    if not expected:
        return VerificationResult(dump, False, "manifest has no sha256")
    actual = sha256_file(dump)
    if actual != expected:
        return VerificationResult(dump, False, "sha256 does not match the manifest")
    return VerificationResult(dump, True, "", manifest)


def _created_at(dump: Path) -> datetime:
    """Creation time from the manifest, falling back to the file mtime."""
    try:
        manifest = json.loads(manifest_path_for(dump).read_text(encoding="utf-8"))
        stamp = str(manifest.get("created_at", ""))
        if stamp:
            return datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(
                tzinfo=timezone.utc
            )
    except (OSError, ValueError):
        pass
    return datetime.fromtimestamp(dump.stat().st_mtime, tz=timezone.utc)


def plan_retention(
    dumps: list[Path], *, retention_days: int, min_keep: int, now: datetime
) -> tuple[list[Path], list[Path]]:
    """Split backups into (expired, retained), newest first.

    ``min_keep`` always wins over ``retention_days``: a short retention window
    can never leave fewer than the configured number of most recent backups.
    """
    if retention_days < 0:
        raise ValueError("retention_days must not be negative")
    if min_keep < 1:
        raise ValueError("min_keep must be at least 1")
    ordered = sorted(dumps, key=_created_at, reverse=True)
    cutoff = now - timedelta(days=retention_days)
    expired: list[Path] = []
    retained: list[Path] = []
    for index, dump in enumerate(ordered):
        if index < min_keep or _created_at(dump) > cutoff:
            retained.append(dump)
        else:
            expired.append(dump)
    return expired, retained


def prune(
    directory: Path,
    *,
    retention_days: int,
    min_keep: int,
    apply: bool,
    now: datetime | None = None,
) -> dict:
    """Plan (and optionally apply) retention for one backup directory."""
    now = now or datetime.now(timezone.utc)
    dumps = sorted(
        path
        for path in directory.glob(DUMP_GLOB)
        if path.is_file() and not path.is_symlink()
    )
    expired, retained = plan_retention(
        dumps, retention_days=retention_days, min_keep=min_keep, now=now
    )
    deleted: list[str] = []
    skipped: list[dict] = []
    for dump in expired:
        verdict = verify_backup(dump)
        if not verdict.ok:
            skipped.append({"dump": dump.name, "reason": verdict.reason})
            continue
        if apply:
            manifest_path_for(dump).unlink(missing_ok=True)
            dump.unlink()
            deleted.append(dump.name)
    return {
        "directory": str(directory),
        "apply": apply,
        "retention_days": retention_days,
        "min_keep": min_keep,
        "total": len(dumps),
        "expired": [dump.name for dump in expired],
        "deleted": deleted,
        "skipped": skipped,
        "retained": [dump.name for dump in retained],
    }


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify or prune SOFRA database backups (dry run by default)."
    )
    parser.add_argument("--dir", default="backups", help="Directory holding the dumps.")
    parser.add_argument(
        "--retention-days",
        type=int,
        default=_env_int("BACKUP_RETENTION_DAYS", 14),
        help="Delete backups older than this many days (env BACKUP_RETENTION_DAYS).",
    )
    parser.add_argument(
        "--min-keep",
        type=int,
        default=_env_int("BACKUP_MIN_KEEP", 7),
        help="Always keep at least this many newest backups (env BACKUP_MIN_KEEP).",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify every backup and report, without planning deletions.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete expired, verified backups (default: dry run).",
    )
    parser.add_argument("--json", action="store_true", help="Machine-readable output.")
    args = parser.parse_args(argv)

    directory = Path(args.dir)
    if not directory.is_dir():
        raise SystemExit(f"{directory} is not a directory.")

    if args.verify:
        results = [
            verify_backup(path).as_dict()
            for path in sorted(directory.glob(DUMP_GLOB))
        ]
        payload: dict = {
            "verified": all(entry["ok"] for entry in results) if results else False,
            "count": len(results),
            "backups": results,
        }
        if not results:
            payload["reason"] = "no backups found"
    else:
        payload = prune(
            directory,
            retention_days=args.retention_days,
            min_keep=args.min_keep,
            apply=args.apply,
        )

    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif args.verify:
        print(f"{payload['count']} backup(s) inspected: verified={payload['verified']}")
        for entry in payload["backups"]:
            state = "ok" if entry["ok"] else f"FAILED ({entry['reason']})"
            print(f"  {entry['dump']}: {state}")
    else:
        mode = "applied" if payload["apply"] else "dry run"
        print(
            f"{payload['total']} backup(s), retention={payload['retention_days']}d, "
            f"min_keep={payload['min_keep']} ({mode})"
        )
        for name in payload["expired"]:
            print(f"  expired: {name}")
        for name in payload["deleted"]:
            print(f"  deleted: {name}")
        for entry in payload["skipped"]:
            print(f"  kept (unverified): {entry['dump']} — {entry['reason']}")
        if not payload["apply"] and payload["expired"]:
            print("  re-run with --apply to delete the expired backups")

    if args.verify and not payload["verified"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
