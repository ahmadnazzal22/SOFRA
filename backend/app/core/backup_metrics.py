"""Expose backup-script state through the normal ``/metrics`` endpoint.

``backend/scripts/backup_database.py`` writes small Prometheus text files (a
"textfile collector" directory, the same convention node_exporter uses).  The
API can read that directory directly, so alerting on backups needs no extra
service, exporter or account.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Iterable, Iterator

from prometheus_client import REGISTRY, CollectorRegistry
from prometheus_client.core import Metric
from prometheus_client.parser import text_string_to_metric_families

logger = logging.getLogger(__name__)

FILE_GLOB = "sofra-backup-*.prom"


class BackupTextfileCollector:
    """Read ``sofra-backup-*.prom`` files on every scrape.

    Reading at scrape time keeps the process stateless: a fresh backup file is
    visible immediately and a missing directory reports nothing instead of
    zeroes, which is what the ``absent()`` alert relies on.
    """

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _files(self) -> Iterator[Path]:
        try:
            yield from sorted(self.directory.glob(FILE_GLOB))
        except OSError:  # pragma: no cover - unreadable directory
            return

    def collect(self) -> Iterable[Metric]:
        for path in self._files():
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as exc:  # pragma: no cover - race with the writer
                logger.warning("could not read backup metrics %s: %s", path.name, exc)
                continue
            try:
                # The parser yields fully-formed Metric objects, ready to expose.
                yield from text_string_to_metric_families(text)
            except ValueError as exc:
                # A half-written file must not break the whole scrape.
                logger.warning(
                    "ignoring malformed backup metrics %s: %s", path.name, exc
                )


def register_backup_metrics(
    directory: str | Path | None = None,
    registry: CollectorRegistry | None = None,
) -> BackupTextfileCollector | None:
    """Register the collector when a directory is configured."""
    resolved = directory or os.getenv("SOFRA_BACKUP_METRICS_DIR", "")
    if not resolved:
        return None
    collector = BackupTextfileCollector(Path(resolved))
    (registry or REGISTRY).register(collector)
    return collector
