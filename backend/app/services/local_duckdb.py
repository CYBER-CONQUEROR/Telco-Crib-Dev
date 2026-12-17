from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

import duckdb

from app.services.dataset_sync_service import Artifact, Snapshot
from app.services.financial_source import FinancialObject


class LocalDuckDBIndex:
    """Read-only index over the prebuilt local TelcoCrib DuckDB database."""

    def __init__(self, settings):
        self.settings = settings
        self.path = Path(settings.financial_duckdb_path).resolve()
        if not self.path.is_file():
            raise OSError("Local DuckDB database file was not found.")
        stat = self.path.stat()
        source = FinancialObject(
            key="local/telcocrib.duckdb", etag=str(stat.st_mtime_ns),
            size=stat.st_size, modified=datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
        )
        stamp = datetime.now(UTC)
        tick = monotonic()
        with duckdb.connect(str(self.path), read_only=True) as db:
            billing_months = tuple(row[0] for row in db.execute("""
                SELECT DISTINCT strftime(bill_dtm, '%Y-%m')
                FROM billing_records WHERE bill_dtm IS NOT NULL
                ORDER BY 1
            """).fetchall())
            credit_months = tuple(row[0] for row in db.execute("""
                SELECT DISTINCT strftime(snapshot_month, '%Y-%m')
                FROM account_credit_monthly WHERE snapshot_month IS NOT NULL
                ORDER BY 1
            """).fetchall())
        billing = Artifact(source, source.etag, self.path, billing_months[-1] if billing_months else "", billing_months)
        credit = tuple(
            Artifact(source, source.etag, self.path, month, ()) for month in credit_months
        )
        self.snapshots = {
            "billing": Snapshot((billing,) if billing_months else (), stamp, tick),
            "BA": Snapshot(credit, stamp, tick),
        }
        self.errors = {}

    def view(self):
        return self.snapshots.copy(), self.errors.copy()

    @staticmethod
    def freshness(snapshot):
        return "available" if snapshot and snapshot.objects else "unavailable"

    def refresh(self, kind):
        # The local database is a fixed, prebuilt snapshot for this run.
        return None

    def _failure(self, kind, reason):
        self.errors[kind] = reason
