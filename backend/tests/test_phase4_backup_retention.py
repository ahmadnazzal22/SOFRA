"""Backup verification and retention (Phase 4).

Everything here runs against a temporary directory of fake archives: no
PostgreSQL connection, no real backup and no deletion outside ``tmp_path``.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import backup_retention as retention  # noqa: E402

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def make_backup(
    directory: Path, when: datetime, *, payload: bytes = b"dump-bytes"
) -> Path:
    stamp = when.strftime("%Y%m%dT%H%M%SZ")
    dump = directory / f"sofra-{stamp}.dump"
    dump.write_bytes(payload)
    manifest = {
        "created_at": stamp,
        "database": "configured",
        "dump_file": dump.name,
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    retention.manifest_path_for(dump).write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )
    return dump


def test_verify_accepts_an_intact_backup(tmp_path: Path) -> None:
    dump = make_backup(tmp_path, NOW - timedelta(days=1))
    result = retention.verify_backup(dump)
    assert result.ok, result.reason


def test_verify_detects_tampering_and_missing_manifest(tmp_path: Path) -> None:
    dump = make_backup(tmp_path, NOW - timedelta(days=1))
    dump.write_bytes(b"different-bytes")
    result = retention.verify_backup(dump)
    assert not result.ok
    assert "sha256" in result.reason or "size" in result.reason

    orphan = tmp_path / "sofra-20260101T000000Z.dump"
    orphan.write_bytes(b"x")
    assert retention.verify_backup(orphan).reason == "manifest missing"


def test_plan_keeps_the_minimum_even_with_zero_retention(tmp_path: Path) -> None:
    dumps = [make_backup(tmp_path, NOW - timedelta(days=offset)) for offset in range(5)]
    expired, retained = retention.plan_retention(
        dumps, retention_days=0, min_keep=3, now=NOW
    )
    assert len(retained) == 3
    assert len(expired) == 2
    # Never drop below the minimum, and always keep the newest.
    assert max(retained, key=lambda path: path.name) in dumps


def test_plan_respects_the_retention_window(tmp_path: Path) -> None:
    fresh = make_backup(tmp_path, NOW - timedelta(days=2))
    stale = make_backup(tmp_path, NOW - timedelta(days=30))
    expired, retained = retention.plan_retention(
        [fresh, stale], retention_days=14, min_keep=1, now=NOW
    )
    assert expired == [stale]
    assert retained == [fresh]


def test_prune_is_a_dry_run_by_default(tmp_path: Path) -> None:
    make_backup(tmp_path, NOW - timedelta(days=1))
    old = make_backup(tmp_path, NOW - timedelta(days=40))
    report = retention.prune(
        tmp_path, retention_days=14, min_keep=1, apply=False, now=NOW
    )
    assert report["expired"] == [old.name]
    assert report["deleted"] == []
    assert old.exists()


def test_prune_deletes_only_expired_and_verified_backups(tmp_path: Path) -> None:
    recent = make_backup(tmp_path, NOW - timedelta(days=1))
    old_ok = make_backup(tmp_path, NOW - timedelta(days=40))
    old_broken = make_backup(tmp_path, NOW - timedelta(days=50))
    old_broken.write_bytes(b"corrupted")

    report = retention.prune(
        tmp_path, retention_days=14, min_keep=1, apply=True, now=NOW
    )

    assert old_ok.name in report["deleted"]
    assert not old_ok.exists()
    assert not retention.manifest_path_for(old_ok).exists()
    # An archive that fails verification is kept and reported, never deleted.
    assert old_broken.exists()
    assert [entry["dump"] for entry in report["skipped"]] == [old_broken.name]
    assert recent.exists()


def test_cli_verify_reports_failure_with_exit_code(tmp_path: Path, capsys) -> None:
    make_backup(tmp_path, NOW - timedelta(days=1))
    broken = make_backup(tmp_path, NOW - timedelta(days=2))
    broken.write_bytes(b"tampered")

    exit_code = retention.main(["--dir", str(tmp_path), "--verify", "--json"])
    assert exit_code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["verified"] is False
    assert payload["count"] == 2


def test_cli_rejects_an_invalid_policy(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        retention.plan_retention([], retention_days=7, min_keep=0, now=NOW)
