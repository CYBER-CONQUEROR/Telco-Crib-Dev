from datetime import UTC, date, datetime
from time import monotonic

import duckdb

from app.services.analytics_service import BillingMonth
from app.services.dataset_sync_service import Artifact, Snapshot
from app.services.financial_source import FinancialObject


class LocalDuckDBSnapshot:
    def __init__(self, settings):
        self.path = settings.duckdb_snapshot_path.resolve(strict=True)
        self.memory_limit = settings.duckdb_memory_limit
        with self.connection() as db:
            rows = db.execute("""
                SELECT dataset, relative_path, source_period, source_bytes, observed_months
                FROM source_manifest
                WHERE loaded_rows > 0 AND loaded_rows = source_rows
                ORDER BY source_period
            """).fetchall()
            for name in ("billing_records", "billing_monthly", "credit_ba_snapshots"):
                db.execute(f"DESCRIBE {name}")
        objects = {"billing": [], "BA": [], "CR": []}
        kinds = {"billing": "billing", "credit_ba": "BA", "credit_cr": "CR"}
        for dataset, source, period, size, months in rows:
            if dataset in kinds:
                artifact = Artifact(FinancialObject(source, "", size, ""), "", self.path, period, tuple(months))
                objects[kinds[dataset]].append(artifact)
        if not any(objects.values()):
            raise ValueError("Snapshot has no reconciled objects.")
        confirmed = datetime.fromtimestamp(self.path.stat().st_mtime, UTC)
        self.snapshots = {
            kind: Snapshot(tuple(items), confirmed, monotonic()) for kind, items in objects.items()
        }

    def connection(self):
        return duckdb.connect(str(self.path), read_only=True, config={
            "threads": 2, "memory_limit": self.memory_limit,
            "max_temp_directory_size": "0B", "enable_external_access": False,
        })

    def view(self):
        return self.snapshots.copy(), {}

    @staticmethod
    def freshness(snapshot):
        return "available" if snapshot and snapshot.objects else "unavailable"


class LocalSnapshotRepository:
    def __init__(self, db, billing, credit):
        self.db = db
        self.billing = billing
        self.credit = {date.fromisoformat(item.period + "-01"): item for item in credit}

    def account_exists(self, account):
        if self.credit and self.db.execute("""
            SELECT 1 FROM credit_ba_snapshots WHERE account_number = ? LIMIT 1
        """, [account]).fetchone():
            return True
        return bool(self.billing and self.db.execute("""
            SELECT 1 FROM billing_records WHERE account_no = ? LIMIT 1
        """, [account]).fetchone())

    def resolve_cr(self, identifier, allowed, as_of):
        period = max((month for month in self.credit if as_of is None or month.isoformat()[:7] <= as_of),
                     default=None)
        if period is None:
            return []
        accounts = list(allowed) if allowed is not None else None
        return [row[0] for row in self.db.execute("""
            WITH snapshot AS NOT MATERIALIZED (
                SELECT account_number, cr_number FROM credit_ba_snapshots WHERE snapshot_month = ?
            )
            SELECT DISTINCT hit.account_number FROM snapshot hit
            WHERE hit.cr_number = ? AND hit.account_number <> ''
              AND (?::VARCHAR[] IS NULL OR hit.account_number IN (SELECT unnest(?::VARCHAR[])))
              AND NOT EXISTS (
                SELECT 1 FROM snapshot other WHERE other.account_number = hit.account_number
                  AND other.cr_number IS DISTINCT FROM hit.cr_number
              )
            ORDER BY hit.account_number LIMIT 51
        """, [period, identifier, accounts, accounts]).fetchall()]

    def credit_record(self, account, as_of):
        periods = [month for month in self.credit if as_of is None or month.isoformat()[:7] <= as_of]
        if not periods:
            return None, []
        rows = self.db.execute("""
            WITH account_credit AS (
                SELECT snapshot_month, credit_score, credit_rank, cr_number
                FROM credit_ba_snapshots
                WHERE account_number = ? AND snapshot_month IN (SELECT unnest(?::DATE[]))
            )
            SELECT DISTINCT snapshot_month, credit_score, credit_rank, cr_number
            FROM account_credit WHERE snapshot_month = (SELECT max(snapshot_month) FROM account_credit)
            LIMIT 2
        """, [account, periods]).fetchall()
        if not rows:
            return None, []
        return self.credit[rows[0][0]], [row[1:] for row in rows]

    def billing_months(self, account, months):
        start, end = (date.fromisoformat(month + "-01") for month in (months[0], months[-1]))
        rows = self.db.execute("""
            SELECT strftime(billing_month, '%Y-%m'), data_status,
                   try_cast(opening_balance AS DECIMAL(38, 8)), try_cast(net_invoice AS DECIMAL(38, 8)),
                   try_cast(recorded_payments AS DECIMAL(38, 8)), try_cast(outstanding_balance AS DECIMAL(38, 8))
            FROM billing_monthly
            WHERE account_no = ? AND billing_month BETWEEN ? AND ?
            ORDER BY billing_month
        """, [account, start, end]).fetchall()
        values, ambiguous = {}, []
        for month, status, *amounts in rows:
            if status == "single_bill_row":
                values[month] = BillingMonth(*amounts)
            else:
                ambiguous.append(month)
        return values, ambiguous
