"""Restore a SOFRA backup into an isolated database.

Safety rules
------------
* The target database name must contain ``test`` or ``restore`` unless
  ``SOFRA_RESTORE_ALLOW_PRODUCTION=1`` is explicitly set.
* ``SOFRA_RESTORE_ISOLATED`` must be set to ``1``.
* The script never drops the source database; it only restores into the target
  named by ``DATABASE_URL``/``TEST_DATABASE_URL``.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore a SOFRA backup into an isolated database.")
    parser.add_argument("dump_file", help="Path to a .dump file created by backup_database.py.")
    parser.add_argument("--target-url-env", default="TEST_DATABASE_URL", help="Environment variable with the target URL.")
    args = parser.parse_args()

    if os.getenv("SOFRA_RESTORE_ISOLATED") != "1":
        raise SystemExit("Set SOFRA_RESTORE_ISOLATED=1 before restoring.")
    target_url = os.getenv(args.target_url_env)
    if not target_url:
        raise SystemExit(f"{args.target_url_env} must be set.")
    db_name = target_url.rsplit("/", 1)[-1].split("?")[0]
    allow_production = os.getenv("SOFRA_RESTORE_ALLOW_PRODUCTION") == "1"
    if not allow_production and not any(token in db_name.lower() for token in ("test", "restore")):
        raise SystemExit(
            f"Refusing to restore into database '{db_name}'. Use a test/restore database."
        )

    pg_restore = shutil.which("pg_restore")
    if pg_restore is None:
        raise SystemExit("pg_restore is not installed or not on PATH.")
    dump_path = Path(args.dump_file)
    if not dump_path.exists():
        raise SystemExit(f"Backup file not found: {dump_path}")

    command = [pg_restore, "--clean", "--if-exists", "--no-owner", "--no-acl", f"--dbname={target_url}", str(dump_path)]
    completed = subprocess.run(command, check=False)
    if completed.returncode not in (0, 1):  # pg_restore returns 1 for non-fatal warnings
        raise SystemExit(f"pg_restore failed with exit code {completed.returncode}.")
    print(f"Restored {dump_path} into {db_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())