"""Backup metrics visible on /metrics (Phase 4).

The backup script writes Prometheus text files; these tests prove the API
exposes them, ignores a half-written file, and reports nothing when the feature
is not configured (which is what the ``absent()`` alert needs).
"""

from __future__ import annotations

from pathlib import Path

from prometheus_client import CollectorRegistry, generate_latest

from app.core.backup_metrics import BackupTextfileCollector, register_backup_metrics

SUCCESS_FILE = """\
# HELP sofra_backup_last_success_timestamp_seconds Unix time of the last successful
# backup.
# TYPE sofra_backup_last_success_timestamp_seconds gauge
sofra_backup_last_success_timestamp_seconds 1763800000
# HELP sofra_backup_last_bytes Size of the last backup archive.
# TYPE sofra_backup_last_bytes gauge
sofra_backup_last_bytes 52428800
"""


def test_success_metrics_are_exposed(tmp_path: Path) -> None:
    (tmp_path / "sofra-backup-success.prom").write_text(SUCCESS_FILE, encoding="utf-8")
    registry = CollectorRegistry()
    register_backup_metrics(tmp_path, registry)

    value = registry.get_sample_value("sofra_backup_last_success_timestamp_seconds")
    assert value == 1763800000
    assert registry.get_sample_value("sofra_backup_last_bytes") == 52428800


def test_failure_file_does_not_hide_the_last_success(tmp_path: Path) -> None:
    (tmp_path / "sofra-backup-success.prom").write_text(SUCCESS_FILE, encoding="utf-8")
    (tmp_path / "sofra-backup-failure.prom").write_text(
        "# TYPE sofra_backup_last_failure_timestamp_seconds gauge\n"
        "sofra_backup_last_failure_timestamp_seconds 1763803600\n",
        encoding="utf-8",
    )
    registry = CollectorRegistry()
    register_backup_metrics(tmp_path, registry)

    assert (
        registry.get_sample_value("sofra_backup_last_success_timestamp_seconds")
        == 1763800000
    )
    assert (
        registry.get_sample_value("sofra_backup_last_failure_timestamp_seconds")
        == 1763803600
    )


def test_malformed_file_is_ignored(tmp_path: Path) -> None:
    (tmp_path / "sofra-backup-success.prom").write_text(
        "sofra_backup_last_success_timestamp_seconds not-a-number\n", encoding="utf-8"
    )
    registry = CollectorRegistry()
    register_backup_metrics(tmp_path, registry)
    assert (
        "sofra_backup_last_success_timestamp_seconds"
        not in generate_latest(registry).decode()
    )


def test_unconfigured_directory_exposes_nothing() -> None:
    registry = CollectorRegistry()
    assert register_backup_metrics("", registry) is None
    assert generate_latest(registry) == b""


def test_collector_reads_files_at_scrape_time(tmp_path: Path) -> None:
    collector = BackupTextfileCollector(tmp_path)
    assert list(collector.collect()) == []
    (tmp_path / "sofra-backup-success.prom").write_text(SUCCESS_FILE, encoding="utf-8")
    families = list(collector.collect())
    assert {family.name for family in families} == {
        "sofra_backup_last_success_timestamp_seconds",
        "sofra_backup_last_bytes",
    }
