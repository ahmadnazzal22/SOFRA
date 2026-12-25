"""Prepare rotation of WAHA secrets in the two local SOFRA .env files.

Rotates:
  - WAHA_API_KEY                (same value in both env files)
  - WAHA_DASHBOARD_PASSWORD     (WAHA env only)
  - WAHA_HOOK_HMAC_KEY          (WAHA env; server alias WAHA_WEBHOOK_HMAC_KEY
                                 must be rotated to the same value)

Safety properties:
  - DRY RUN by default. Nothing is written unless --apply is passed.
  - New values are generated locally with secrets.token_urlsafe(48).
  - Neither old nor new values are ever printed; only non-reversible
    SHA-256 fingerprints (first 12 hex chars) and key names appear in output.
  - Writes are atomic (temp file in the same directory + os.replace), with
    mode 0600. No .bak file with plaintext secrets is created.
  - Aborts if a key is missing/duplicated or if the linked pairs currently
    disagree, so a broken webhook cannot be rotated into a worse state.
  - Never starts, stops or restarts Docker containers or services.

Usage:
    python rotate_waha_secrets.py                 # dry run, no writes
    python rotate_waha_secrets.py --apply         # write both .env files
    python rotate_waha_secrets.py --verify        # read-only HTTP checks
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WAHA_ENV = HERE.parent / "experiments" / "waha-isolated" / ".env"
SERVER_ENV = HERE / ".env"

MIN_LENGTH = 32
TOKEN_BYTES = 48

# (label, file, key) triples. Linked keys share one generated value.
PAIRS = {
    "api": [
        (WAHA_ENV, "WAHA_API_KEY"),
        (SERVER_ENV, "WAHA_API_KEY"),
    ],
    "hmac": [
        (WAHA_ENV, "WAHA_HOOK_HMAC_KEY"),
        (SERVER_ENV, "WAHA_WEBHOOK_HMAC_KEY"),
    ],
}
SINGLE = [
    (WAHA_ENV, "WAHA_DASHBOARD_PASSWORD"),
]


def fingerprint(value: str) -> str:
    """Non-reversible short digest, safe to print."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def read_lines(path: Path) -> list[str]:
    """Read preserving original line endings (no universal-newline rewrite)."""
    return path.read_bytes().decode("utf-8").splitlines(keepends=True)


def pattern(key: str) -> re.Pattern[str]:
    return re.compile(rf"^(\s*{re.escape(key)}\s*=\s*)(.*?)(\r?\n)?$")


def locate(lines: list[str], key: str) -> tuple[int, re.Match[str], str]:
    matches: list[tuple[int, re.Match[str], str]] = []
    regex = pattern(key)
    for index, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        match = regex.match(stripped)
        if match:
            matches.append((index, match, match.group(2).strip().strip('"').strip("'")))
    if len(matches) != 1:
        raise RuntimeError(f"{key}: expected exactly one entry, found {len(matches)}")
    return matches[0]


def set_value(lines: list[str], key: str, value: str) -> None:
    index, match, _ = locate(lines, key)
    stripped = lines[index].rstrip("\r\n")
    newline = lines[index][len(stripped) :]
    lines[index] = stripped[: match.start(2)] + value + stripped[match.end(2) :] + newline


def preflight() -> None:
    for path in (WAHA_ENV, SERVER_ENV):
        if not path.is_file():
            raise RuntimeError(f"missing env file: {path}")
    for group in PAIRS.values():
        for path, key in group:
            locate(read_lines(path), key)
    for path, key in SINGLE:
        locate(read_lines(path), key)
    for label, group in PAIRS.items():
        values = [locate(read_lines(path), key)[2] for path, key in group]
        if len(set(values)) != 1:
            raise RuntimeError(f"{label}: linked values disagree; refusing to rotate")


def atomic_write(path: Path, lines: list[str]) -> None:
    payload = "".join(lines).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def rotate(apply: bool) -> int:
    preflight()

    generated = {
        label: secrets.token_urlsafe(TOKEN_BYTES) for label in PAIRS
    }
    generated["dashboard"] = secrets.token_urlsafe(TOKEN_BYTES)
    if min(len(v) for v in generated.values()) < MIN_LENGTH:
        raise RuntimeError("generated value is shorter than the minimum")
    if len(set(generated.values())) != len(generated):
        raise RuntimeError("generated values are not unique")

    originals: dict[Path, list[str]] = {
        WAHA_ENV: read_lines(WAHA_ENV),
        SERVER_ENV: read_lines(SERVER_ENV),
    }
    updated = {path: list(lines) for path, lines in originals.items()}

    for path, key in PAIRS["api"]:
        set_value(updated[path], key, generated["api"])
    for path, key in PAIRS["hmac"]:
        set_value(updated[path], key, generated["hmac"])
    for path, key in SINGLE:
        set_value(updated[path], key, generated["dashboard"])

    print("rotation plan:")
    print(f"  {WAHA_ENV}: WAHA_API_KEY, WAHA_HOOK_HMAC_KEY, WAHA_DASHBOARD_PASSWORD")
    print(f"  {SERVER_ENV}: WAHA_API_KEY, WAHA_WEBHOOK_HMAC_KEY")
    print("new fingerprints (sha256[:12], non-reversible; values are not shown):")
    for label, key in [
        ("api", "WAHA_API_KEY (both env files)"),
        ("hmac", "WAHA_HOOK_HMAC_KEY / WAHA_WEBHOOK_HMAC_KEY"),
        ("dashboard", "WAHA_DASHBOARD_PASSWORD"),
    ]:
        value = generated[label]
        print(f"  {key}: {fingerprint(value)} (length {len(value)})")
    print("mode: " + ("APPLY - files will be written" if apply else "DRY RUN - no files written"))

    if not apply:
        print("no changes made. Pass --apply only after explicit approval.")
        return 0

    written: list[Path] = []
    try:
        for path in (WAHA_ENV, SERVER_ENV):
            atomic_write(path, updated[path])
            written.append(path)
    except Exception:
        try:
            for path in written:
                atomic_write(path, originals[path])
        except Exception as rollback_exc:  # noqa: BLE001
            print(f"ERROR: rollback failed: {type(rollback_exc).__name__}", file=sys.stderr)
        raise  # preserve the original error, never mask it with a rollback error

    print("written atomically with mode 0600; no plaintext backup was created.")
    print("no container or service was restarted. Recreate WAHA and restart the")
    print("SOFRA WhatsApp service yourself, then run: python rotate_waha_secrets.py --verify")
    return 0


def verify() -> int:
    """Read-only consistency and HTTP checks; prints status codes only."""
    import httpx

    preflight()
    waha = read_lines(WAHA_ENV)
    server = read_lines(SERVER_ENV)
    for label, group in PAIRS.items():
        values = [locate(waha if path == WAHA_ENV else server, key)[2] for path, key in group]
        print(f"consistency[{label}]: {'ok' if len(set(values)) == 1 else 'MISMATCH'}")

    keys = (
        "WAHA_API_KEY",
        "WAHA_DASHBOARD_PASSWORD",
        "WAHA_DASHBOARD_USERNAME",
        "WAHA_HOOK_HMAC_KEY",
        "WAHA_BASE_URL",
    )
    values = {key: locate(waha, key)[2] for key in keys}

    base = values.get("WAHA_BASE_URL", "http://127.0.0.1:3100").rstrip("/")
    with httpx.Client(timeout=10) as client:
        try:
            response = client.get(f"{base}/api/sessions", headers={"X-Api-Key": values["WAHA_API_KEY"]})
            print(f"waha_api_with_key: HTTP {response.status_code}")
        except Exception as exc:  # noqa: BLE001
            print(f"waha_api_with_key: ERROR {type(exc).__name__}")
        try:
            response = client.get(f"{base}/api/sessions")
            print(f"waha_api_without_key: HTTP {response.status_code}")
        except Exception as exc:  # noqa: BLE001
            print(f"waha_api_without_key: ERROR {type(exc).__name__}")
        try:
            response = client.get(
                f"{base}/dashboard",
                auth=(values["WAHA_DASHBOARD_USERNAME"], values["WAHA_DASHBOARD_PASSWORD"]),
                follow_redirects=True,
            )
            print(f"waha_dashboard: HTTP {response.status_code}")
        except Exception as exc:  # noqa: BLE001
            print(f"waha_dashboard: ERROR {type(exc).__name__}")

    host = locate(server, "SOFRA_WHATSAPP_HOST")[2]
    port = locate(server, "SOFRA_WHATSAPP_PORT")[2]
    with httpx.Client(timeout=10) as client:
        try:
            response = client.get(f"http://{host}:{port}/ready")
            data = response.json() if response.status_code == 200 else {}
            print(
                f"sofra_ready: HTTP {response.status_code} "
                f"provider={data.get('provider', '<none>')} "
                f"mock_meta={data.get('mock_meta', '<none>')} "
                f"real_send_enabled={data.get('real_send_enabled', '<none>')}"
            )
        except Exception as exc:  # noqa: BLE001
            print(f"sofra_ready: ERROR {type(exc).__name__}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="actually write the files")
    parser.add_argument("--verify", action="store_true", help="read-only consistency and HTTP checks")
    args = parser.parse_args()
    if args.verify and args.apply:
        print("ERROR: --verify and --apply are mutually exclusive", file=sys.stderr)
        return 2
    try:
        return verify() if args.verify else rotate(apply=args.apply)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
