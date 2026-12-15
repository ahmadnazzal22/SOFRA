"""Create a compressed PostgreSQL backup for SOFRA.

This script never modifies the source database.  It invokes ``pg_dump`` and
writes a single ``.dump`` file plus a small manifest.  Secrets are not included
in the manifest.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def _pg_dump_url(url: str) -> str:
    """pg_dump needs a libpq URL: strip the SQLAlchemy driver and options."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    parts = urlsplit(url)
    scheme = parts.scheme.split("+")[0]
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "options"]
    return urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), ""))


def _env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise SystemExit(f"{name} must be set.")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description="Back up a SOFRA PostgreSQL database.")
    parser.add_argument("--output-dir", default="backups", help="Directory for backup files.")
    parser.add_argument("--label", default="", help="Optional label included in the file name.")
    parser.add_argument(
        "--metrics-dir",
        default=os.getenv("SOFRA_BACKUP_METRICS_DIR", ""),
        help="Directory watched by the Prometheus textfile collector (optional).",
    )
    args = parser.parse_args()
    started = time.monotonic()

    database_url = _env("DATABASE_URL")
    pg_dump = shutil.which("pg_dump")
    if pg_dump is None:
        raise SystemExit("pg_dump is not installed or not on PATH.")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    label = f"-{args.label}" if args.label else ""
    dump_path = output_dir / f"sofra-{timestamp}{label}.dump"
    manifest_path = output_dir / f"sofra-{timestamp}{label}.manifest.json"

    command = [pg_dump, "--format=custom", "--no-owner", "--no-acl", f"--file={dump_path}", _pg_dump_url(database_url)]
    completed = subprocess.run(command, check=False)
    if completed.returncode != 0:
        if dump_path.exists():
            dump_path.unlink()
        write_backup_metrics(args.metrics_dir, success=False)
        raise SystemExit(f"pg_dump failed with exit code {completed.returncode}.")

    manifest = {
        "created_at": timestamp,
        "database": database_url.split("@")[-1] if "@" in database_url else "configured",
        "dump_file": dump_path.name,
        "bytes": dump_path.stat().st_size,
        "sha256": _sha256(dump_path),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    write_backup_metrics(
        args.metrics_dir,
        success=True,
        bytes_written=manifest["bytes"],
        duration_seconds=time.monotonic() - started,
    )
    print(f"Backup written to {dump_path}")
    print(f"Manifest written to {manifest_path}")
    return 0


def write_backup_metrics(
    metrics_dir: str | None,
    *,
    success: bool,
    bytes_written: int = 0,
    duration_seconds: float = 0.0,
) -> None:
    """Publish the backup outcome for the Prometheus textfile collector.

    Two separate files are used so a failure never erases the last success
    timestamp the stale-backup alert depends on.  Missing directory means the
    feature is disabled and the backup still succeeds.
    """
    if not metrics_dir:
        return
    directory = Path(metrics_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        now = int(time.time())
        if success:
            name = "sofra-backup-success.prom"
            body = (
                "# HELP sofra_backup_last_success_timestamp_seconds "
                "Unix time of the last successful backup.\n"
                "# TYPE sofra_backup_last_success_timestamp_seconds gauge\n"
                f"sofra_backup_last_success_timestamp_seconds {now}\n"
                "# HELP sofra_backup_last_bytes Size of the last backup archive.\n"
                "# TYPE sofra_backup_last_bytes gauge\n"
                f"sofra_backup_last_bytes {int(bytes_written)}\n"
                "# HELP sofra_backup_last_duration_seconds Wall time of the last backup.\n"
                "# TYPE sofra_backup_last_duration_seconds gauge\n"
                f"sofra_backup_last_duration_seconds {round(duration_seconds, 3)}\n"
            )
        else:
            name = "sofra-backup-failure.prom"
            body = (
                "# HELP sofra_backup_last_failure_timestamp_seconds "
                "Unix time of the last failed backup attempt.\n"
                "# TYPE sofra_backup_last_failure_timestamp_seconds gauge\n"
                f"sofra_backup_last_failure_timestamp_seconds {now}\n"
            )
        target = directory / name
        temporary = target.with_name(target.name + ".tmp")
        temporary.write_text(body, encoding="utf-8")
        temporary.replace(target)
    except OSError as exc:  # never fail a good backup over a metrics file
        print(f"warning: could not write backup metrics: {exc}", file=sys.stderr)


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())