"""Build, verify and audit a de-identified historical refund copy.

Four subcommands, all refusing anything that looks like a shared, dev or
production database:

``build``
    Read an approved snapshot/replica read-only and write a pseudonymized
    package (JSONL + manifest) to a directory.
``verify``
    Check a package's hashes, columns, row counts and redaction marks. No
    database is contacted.
``schema-check``
    Compare the Alembic head recorded at export with the target's single
    ``alembic_version`` row and the columns the package needs.
``run``
    Verify the package, load it into an empty isolated database, verify the
    imported relations and run the historical refund audit there.

Exit codes: ``0`` audit conclusive and everything clean, ``1`` findings or
integrity issues, ``2`` a guardrail refused or the package is invalid, ``3``
no refund was audited (inconclusive).

Examples::

    python scripts/historical_audit_copy.py build \
        --source-url "$SOFRA_AUDIT_SOURCE_URL" \
        --confirm-source-database sofra_audit_snapshot \
        --source-kind snapshot \
        --authorization-reference CHG-1234 \
        --output /tmp/sofra-audit-package \
        --pseudonym-key-file /secure/audit-pseudonym.key

    python scripts/historical_audit_copy.py run \
        --package /tmp/sofra-audit-package \
        --target-url "postgresql+psycopg://sofra@127.0.0.1:5432/sofra_audit" \
        --confirm-target-database sofra_audit \
        --output /tmp/sofra-audit-report.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):  # allow ``python scripts/historical_audit_copy.py``
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.finance.audit_copy import (  # noqa: E402
    AuditCopyError,
    build_package,
    guard_source,
    guard_target,
    load_key,
    run_on_copy,
    verify_package,
    verify_schema_parity,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="write a de-identified package")
    build.add_argument("--source-url", required=True)
    build.add_argument("--confirm-source-database", required=True)
    build.add_argument(
        "--source-kind",
        required=True,
        choices=("snapshot", "replica", "imported-copy"),
        help="A primary/production database is never accepted.",
    )
    build.add_argument("--authorization-reference", required=True)
    build.add_argument("--output", required=True)
    build.add_argument("--pseudonym-key-file", default=None)
    build.add_argument("--created-before", default=None)
    build.add_argument("--limit", type=int, default=None)

    verify = sub.add_parser("verify", help="check a package without a database")
    verify.add_argument("--package", required=True)

    schema = sub.add_parser(
        "schema-check", help="compare the source and target Alembic heads"
    )
    schema.add_argument("--package", required=True)
    schema.add_argument("--target-url", required=True)
    schema.add_argument("--confirm-target-database", required=True)

    run = sub.add_parser("run", help="load into an isolated database and audit")
    run.add_argument("--package", required=True)
    run.add_argument("--target-url", required=True)
    run.add_argument("--confirm-target-database", required=True)
    run.add_argument("--output", default=None)
    return parser


def _write(payload: dict, output: str | None) -> None:
    body = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True)
    if output:
        Path(output).write_text(body + "\n", encoding="utf-8")
        print(f"report written to {output}")
    else:
        print(body)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "build":
            # Refuse a shared/production source before reading any key material.
            guard_source(
                args.source_url,
                args.confirm_source_database,
                args.source_kind,
                args.authorization_reference,
            )
            created_before = None
            if args.created_before:
                try:
                    created_before = datetime.fromisoformat(args.created_before)
                except ValueError:
                    raise AuditCopyError(
                        "--created-before must be an ISO-8601 timestamp"
                    ) from None
            manifest = build_package(
                source_url=args.source_url,
                confirm_source=args.confirm_source_database,
                source_kind=args.source_kind,
                authorization_reference=args.authorization_reference,
                output_dir=args.output,
                key=load_key(args.pseudonym_key_file),
                created_before=created_before,
                limit=args.limit,
            )
            summary = {
                "package": args.output,
                "format": manifest["format"],
                "schema_revision": manifest["source"]["schema_revision"],
                "key_id": manifest["pseudonymization"]["key_id"],
                "rows": {entry["name"]: entry["rows"] for entry in manifest["tables"]},
            }
            print(json.dumps(summary, indent=2, ensure_ascii=False, sort_keys=True))
            return 0

        if args.command == "verify":
            verification = verify_package(args.package)
            _write(verification, None)
            return 1 if verification["issues"] else 0

        if args.command == "schema-check":
            guard_target(args.target_url, args.confirm_target_database)
            parity = verify_schema_parity(
                package_dir=args.package, target_url=args.target_url
            )
            _write(parity, None)
            return 0 if parity["clean"] else 1

        report = run_on_copy(
            package_dir=args.package,
            target_url=args.target_url,
            confirm_target=args.confirm_target_database,
        )
        _write(report, args.output)
        audit = report["audit"]
        print(f"refunds audited: {audit['total']}")
        for name, value in sorted(audit["counts"].items()):
            print(f"  {name}: {value}")
        print(
            "integrity issues: "
            f"{len(report['integrity']['introduced'])} introduced, "
            f"{len(report['integrity']['issues'])} observed"
        )
        if not audit["total"]:
            return 3
        clean = (
            audit["conclusive"]
            and not report["integrity"]["introduced"]
            and not report["package_issues"]
        )
        return 0 if clean else 1
    except AuditCopyError as exc:
        print(f"Refusing to run: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
