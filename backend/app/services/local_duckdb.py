from datetime import UTC, datetime
from time import monotonic

import duckdb

from app.services.dataset_sync_service import Artifact, Snapshot
from app.services.financial_source import FinancialObject


class LocalDuckDBIndex:
    """Read-only coverage for a prepared DuckDB snapshot."""

    def __init__(self, settings):
        self.settings = settings
        self.path = settings.financial_duckdb_path.resolve(strict=True)
        with self.connection() as db:
            rows = db.execute("""
                SELECT dataset, relative_path, source_period, source_bytes, observed_months
                FROM source_manifest WHERE loaded_rows > 0 AND loaded_rows = source_rows
                ORDER BY source_period
            """).fetchall()
            for table in ("billing_records", "credit_ba_snapshots"):
                db.execute(f"DESCRIBE {table}")

        objects = {"billing": [], "BA": [], "CR": []}
        kinds = {"billing": "billing", "credit_ba": "BA", "credit_cr": "CR"}
        for dataset, source, period, size, months in rows:
            if dataset in kinds:
                item = FinancialObject(source, "", size, "")
                objects[kinds[dataset]].append(Artifact(item, "", self.path, period, tuple(months)))
        stamp = datetime.fromtimestamp(self.path.stat().st_mtime, UTC)
        tick = monotonic()
        self.snapshots = {kind: Snapshot(tuple(items), stamp, tick) for kind, items in objects.items()}

    def connection(self):
        return duckdb.connect(str(self.path), read_only=True, config={
            "threads": 2, "memory_limit": self.settings.duckdb_memory_limit,
            "max_temp_directory_size": "0B", "enable_external_access": False,
        })

    def view(self):
        return self.snapshots.copy(), {}

    @staticmethod
    def freshness(snapshot):
        return "available" if snapshot and snapshot.objects else "unavailable"
