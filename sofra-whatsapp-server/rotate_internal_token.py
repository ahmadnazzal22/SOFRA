"""Rotate SOFRA_WHATSAPP_INTERNAL_TOKEN in a local .env file.

Usage:
    python rotate_internal_token.py            # rotate ./.env in place
    python rotate_internal_token.py --dry-run  # show what would change

The new token is never printed. Only a short non-reversible fingerprint is shown so
an operator can confirm the file changed. The previous value is not logged either.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

KEY = "SOFRA_WHATSAPP_INTERNAL_TOKEN"
MIN_LENGTH = 32


def fingerprint(value: str) -> str:
    """Non-reversible short digest, safe to print."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def rotate(env_path: Path, dry_run: bool = False, length: int = 48) -> int:
    if not env_path.exists():
        print(f"ERROR: {env_path} not found", file=sys.stderr)
        return 1

    token = secrets.token_urlsafe(length)
    lines = env_path.read_text(encoding="utf-8").splitlines(keepends=True)
    replaced = False

    for index, line in enumerate(lines):
        if line.strip().startswith(f"{KEY}="):
            lines[index] = f"{KEY}={token}\n"
            replaced = True
            break

    if not replaced:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] = lines[-1] + "\n"
        lines.append(f"{KEY}={token}\n")

    print(f"target: {env_path}")
    print(f"{KEY}: new fingerprint {fingerprint(token)} (length {len(token)})")
    if dry_run:
        print("dry run: file not modified")
        return 0

    backup = env_path.with_suffix(env_path.suffix + ".bak")
    shutil.copy2(env_path, backup)
    os.chmod(backup, 0o600)

    fd, tmp_name = tempfile.mkstemp(dir=str(env_path.parent), prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.writelines(lines)
        os.replace(tmp_name, env_path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)

    os.chmod(env_path, 0o600)
    print(f"written. previous file backed up to {backup.name}")
    print("restart the service to load the new token; callers must be updated with it.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", default=".env", help="path to the env file (default: ./.env)")
    parser.add_argument("--dry-run", action="store_true", help="do not modify the file")
    parser.add_argument("--length", type=int, default=48, help="token length before encoding")
    args = parser.parse_args()

    if args.length < MIN_LENGTH:
        print(f"ERROR: --length must be >= {MIN_LENGTH}", file=sys.stderr)
        return 2

    return rotate(Path(args.env_file), dry_run=args.dry_run, length=args.length)


if __name__ == "__main__":
    raise SystemExit(main())
