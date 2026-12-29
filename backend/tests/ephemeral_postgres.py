"""Disposable PostgreSQL harness for the backend test suite.

Every pytest session gets a brand-new cluster in an OS temporary directory on a
random loopback port (never the shared ``55620`` port). It creates a
non-superuser application role and a database literally named ``sofra_test``,
runs the full Alembic chain through a supplied connection, and seeds the
approved test catalog. Shared ``sofra_dev`` / ``sofra_test`` instances are
never read or written; the cluster and its data directory are removed at the
end of the session.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session


def _pg_bin() -> Path:
    """Locate PostgreSQL server binaries across dev machines and CI runners.

    Preference order: $SOFRA_PG_BIN override, then the newest installed
    server under Program Files (18 down to 13), then initdb on PATH.
    """
    import os as _os
    import shutil as _shutil

    override = _os.getenv("SOFRA_PG_BIN", "").strip()
    if override:
        return Path(override)
    candidates = [Path(r"C:\Program Files\PostgreSQL\18\bin")]
    candidates += [
        Path(r"C:\Program Files\PostgreSQL") / str(v) / "bin"
        for v in range(17, 12, -1)
    ]
    # Linux distro installs (apt postgresql-<ver>), newest first.
    candidates += sorted(
        Path("/usr/lib/postgresql").glob("*/bin"), reverse=True
    )
    candidates.append(Path("/usr/local/pgsql/bin"))
    on_path = _shutil.which("initdb")
    if on_path:
        candidates.append(Path(on_path).parent)
    for candidate in candidates:
        if _has_binaries(candidate):
            return candidate
    return candidates[0]


def _has_binaries(path: Path) -> bool:
    return ((path / "initdb.exe").exists() or (path / "initdb").exists()) and (
        (path / "pg_ctl.exe").exists() or (path / "pg_ctl").exists()
    )


BIN = _pg_bin()
INITDB_BIN = "initdb.exe" if (BIN / "initdb.exe").exists() else "initdb"
PG_CTL_BIN = "pg_ctl.exe" if (BIN / "pg_ctl.exe").exists() else "pg_ctl"
BACKEND_ROOT = Path(__file__).resolve().parents[1]
SHARED_PORT = 55620


@dataclass(frozen=True)
class EphemeralDatabase:
    """Connection details for the throwaway cluster (no real secret)."""

    port: int
    data_dir: Path
    test_url: str
    admin_url: str


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    assert port != SHARED_PORT, "The shared PostgreSQL port is forbidden."
    return port


def _run(args: list[str], capture: bool = False) -> None:
    # pg_ctl daemonizes the server; captured pipes would stay open in the child.
    if capture:
        result = subprocess.run(args, capture_output=True, text=True)
        if result.returncode:
            detail = (result.stderr or result.stdout or "").strip()[-800:]
            raise RuntimeError(
                f"Command failed ({result.returncode}): {' '.join(args)}\n{detail}"
            )
        return
    result = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(args)}")


def _remove_workdir(workdir: Path) -> None:
    """Remove the cluster directory, retrying the Windows file-lock window.

    A silent ``ignore_errors`` leaves a full data directory (thousands of
    files) in the OS temp folder whenever a postgres child still holds a
    handle for a moment after ``pg_ctl stop`` returns.
    """
    for attempt in (1, 2, 3):
        shutil.rmtree(workdir, ignore_errors=True)
        if not workdir.exists():
            return
        time.sleep(0.5 * attempt)
    print(
        f"[ephemeral-pg] WARNING: could not remove {workdir}; delete it manually",
        file=sys.stderr,
        flush=True,
    )


def _seed_test_catalog(engine: Any) -> None:
    """Apply the approved test-only catalog inside the disposable cluster."""
    from app.services.catalog_source_import import parse_catalog_source
    from app.services.zarqa_test_catalog import import_zarqa_test_catalog

    project_root = BACKEND_ROOT.parent
    source_path = project_root / "DATA" / "قوائم_المطاعم_بدون_السعر_السابق_والموقع.md"
    relative_path = source_path.relative_to(project_root).as_posix()
    source = parse_catalog_source(
        relative_path, source_path.read_text(encoding="utf-8")
    )
    with Session(engine) as db:
        import_zarqa_test_catalog(db, source)
        db.commit()


@contextmanager
def ephemeral_test_database() -> Generator[EphemeralDatabase, None, None]:
    """Provision, expose via environment variables, then destroy a test cluster."""
    if not _has_binaries(BIN):
        raise RuntimeError(
            "PostgreSQL server binaries (initdb/pg_ctl) not found under "
            f"{BIN}; install PostgreSQL or set SOFRA_PG_BIN to its bin directory."
        )

    # Not %TEMP%: on GitHub windows runners initdb cannot create the data
    # directory under the short-path temp folder (Permission denied), while
    # the workspace filesystem behaves like a normal local temp dir.
    workdir = Path(
        tempfile.mkdtemp(prefix="sofra-full-suite-pg-", dir=str(BACKEND_ROOT.parent))
    )
    data = workdir / "data"
    log = workdir / "postgres.log"
    socket_dir = workdir / "socket"
    socket_dir.mkdir(mode=0o700)
    port = _free_port()
    base = f"postgresql+psycopg://{{user}}@127.0.0.1:{port}/sofra_test"
    test_url = base.format(user="sofra")
    admin_url = base.format(user="postgres")
    admin_root = f"postgresql+psycopg://postgres@127.0.0.1:{port}/postgres"
    admin: Any = None
    app_engine: Any = None
    saved = {
        key: os.environ.get(key)
        for key in (
            "TEST_DATABASE_URL",
            "ADMIN_TEST_DATABASE_URL",
            "SOFRA_TEST_DATABASE_NAME",
        )
    }
    try:
        initdb_args = [
            str(BIN / INITDB_BIN),
            "-D",
            str(data),
            "-U",
            "postgres",
            "--auth=trust",
            "--encoding=UTF8",
            "--locale=C",
            "--no-instructions",
        ]
        try:
            _run(initdb_args, capture=True)
        except RuntimeError:
            # Fallback for runners where initdb cannot create the directory
            # under %TEMP% (Permission denied): pre-create it, then retry.
            # PG18 rejects a pre-created directory on the first attempt, so
            # this must not run unconditionally.
            data.mkdir(parents=True, exist_ok=True)
            time.sleep(1)
            _run(initdb_args, capture=True)
        try:
            _run(
                [
                    str(BIN / PG_CTL_BIN),
                    "-D",
                    str(data),
                    "-l",
                    str(log),
                    "-o",
                    # unix_socket_directories: the distro default
                    # /var/run/postgresql is not writable by the test user
                    # on CI runners (lock-file Permission denied at start).
                    f"-p {port} -h 127.0.0.1 -c unix_socket_directories={socket_dir.as_posix()}",
                    "-w",
                    "start",
                ]
            )
        except RuntimeError:
            detail = ""
            try:
                detail = log.read_text(encoding="utf-8", errors="ignore")[-1200:]
            except OSError:
                pass
            raise RuntimeError(
                f"pg_ctl start failed; server log tail:\n{detail}"
            ) from None
        admin = create_engine(admin_root, connect_args={"connect_timeout": 5})
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            # NOCREATEROLE is required by the audit append-only regression test.
            conn.execute(
                text("CREATE ROLE sofra LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE")
            )
            conn.execute(text("CREATE DATABASE sofra_test OWNER sofra"))
        admin.dispose()
        admin = create_engine(admin_url, connect_args={"connect_timeout": 5})
        with admin.begin() as connection:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
            connection.execute(text("CREATE SCHEMA IF NOT EXISTS sofra_core"))
            connection.execute(text("ALTER SCHEMA sofra_core OWNER TO sofra"))
        admin.dispose()
        admin = None

        schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip()
        app_engine = create_engine(
            test_url,
            connect_args={
                "connect_timeout": 5,
                "options": f"-c search_path={schema},public",
            },
        )
        alembic_config = Config(str(BACKEND_ROOT / "alembic.ini"))
        with app_engine.begin() as connection:
            alembic_config.attributes["connection"] = connection
            command.upgrade(alembic_config, "head")
            command.current(alembic_config, check_heads=True)
        _seed_test_catalog(app_engine)
        app_engine.dispose()
        app_engine = None

        os.environ["TEST_DATABASE_URL"] = test_url
        os.environ["ADMIN_TEST_DATABASE_URL"] = admin_url
        os.environ["SOFRA_TEST_DATABASE_NAME"] = "sofra_test"

        print(
            f"[ephemeral-pg] disposable cluster ready on 127.0.0.1:{port}, "
            "database sofra_test (no shared database contacted)",
            flush=True,
        )
        yield EphemeralDatabase(port, workdir, test_url, admin_url)
    finally:
        for engine in (app_engine, admin):
            if engine is not None:
                engine.dispose()
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        if (data / "PG_VERSION").exists():
            try:
                _run([str(BIN / PG_CTL_BIN), "-D", str(data), "-m", "fast", "-w", "stop"])
            except RuntimeError:
                # A failed start leaves PG_VERSION behind with no running server;
                # do not mask the original setup error during teardown.
                pass
        _remove_workdir(workdir)
        state = "removed" if not workdir.exists() else "still present"
        print(
            f"[ephemeral-pg] disposable cluster on port {port} {state}",
            flush=True,
        )
