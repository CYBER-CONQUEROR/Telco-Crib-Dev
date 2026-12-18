from calendar import monthrange
from datetime import date, datetime, time

from app.services.dataset_validation_service import BILLING_COLUMNS, CSV, PARQUET


def _paths(artifacts):
    return [str(item.path) for item in artifacts]


class CustomerRepository:
    def __init__(self, db, billing, credit, direct_settings=None, local_duckdb=False):
        self.db = db
        self.billing = billing
        self.credit = credit
        self.direct_settings = direct_settings
        self.local_duckdb = local_duckdb

    def _billing_sources(self, artifacts):
        if not self.direct_settings:
            if artifacts:
                yield PARQUET, [_paths(artifacts)], False
            return
        csv_files = [item for item in artifacts if item.source.key.lower().endswith(".csv")]
        parquet_files = [item for item in artifacts if item.source.key.lower().endswith(".parquet")]
        if csv_files:
            amounts = ", ".join(f"CAST(NULLIF(TRIM({column}), '') AS DECIMAL(38, 8)) AS {column}"
                                for column in BILLING_COLUMNS[4:])
            yield f"""(
                SELECT trim(account_no) AS account_no, nullif(trim(product_serial_num), '') AS product_serial_num,
                       strptime(nullif(trim(bill_dtm), ''), ?) AS bill_dtm,
                       strptime(nullif(trim(payment_due_dtm), ''), ?) AS payment_due_dtm, {amounts}
                FROM {CSV}
            )""", [self.direct_settings.billing_date_format, self.direct_settings.billing_due_date_format,
                   _paths(csv_files)], False
        if parquet_files:
            yield PARQUET, [_paths(parquet_files)], True

    def account_exists(self, account: str) -> bool:
        if self.local_duckdb:
            return bool(self.db.execute("""
                SELECT 1 FROM credit_ba_snapshots WHERE account_number = ?
                UNION ALL SELECT 1 FROM billing_records WHERE account_no = ? LIMIT 1
            """, [account, account]).fetchone())
        if self.direct_settings and self.credit_record(account, None)[1]:
            return True
        for source, params, _ in self._billing_sources(self.billing):
            predicate = "trim(account_no)" if self.direct_settings else "account_no"
            if self.db.execute(f"SELECT 1 FROM {source} WHERE {predicate} = ? LIMIT 1",
                               [*params, account]).fetchone():
                return True
        return not self.direct_settings and bool(self.credit_record(account, None)[1])

    def credit_record(self, account: str, as_of: str | None):
        periods = {date.fromisoformat(item.period + "-01"): item for item in self.credit
                   if as_of is None or item.period <= as_of}
        if not periods:
            return None, []
        if self.local_duckdb:
            rows = self.db.execute("""
                WITH matches AS (
                    SELECT snapshot_month, credit_score, credit_rank, cr_number
                    FROM credit_ba_snapshots
                    WHERE account_number = ? AND snapshot_month IN (SELECT unnest(?::DATE[]))
                )
                SELECT DISTINCT snapshot_month, credit_score, credit_rank, cr_number FROM matches
                WHERE snapshot_month = (SELECT max(snapshot_month) FROM matches) LIMIT 2
            """, [account, list(periods)]).fetchall()
            return (periods[rows[0][0]], [row[1:] for row in rows]) if rows else (None, [])
        for item in reversed(periods.values()):
            records = self.db.execute("""
                SELECT DISTINCT credit_score, credit_rank, cr_number
                FROM read_parquet(?) WHERE account_number = ? LIMIT 2
            """, [str(item.path), account]).fetchall()
            if records:
                return item, records
        return None, []

    def billing_rows(self, account: str, months: tuple[str, ...]):
        if not months:
            return []
        start = date.fromisoformat(months[0] + "-01")
        end = self._month_end(months[-1])
        eligible = [item for item in self.billing if set(months).intersection(item.months)]
        sources = [("billing_records", [], True)] if self.local_duckdb else self._billing_sources(eligible)
        rows = []
        for source, parameters, bill_level in sources:
            if bill_level:
                account_column = "account_no" if self.local_duckdb else "trim(account_no)"
                sql = f"""
                    SELECT bill_dtm::TIMESTAMP, invoice_no::VARCHAR, payment_due_dtm::TIMESTAMP,
                           bill_settled_dtm::TIMESTAMP, try_cast(balance_fwd_amt AS DECIMAL(38, 8)),
                           try_cast(invoice_net_amt AS DECIMAL(38, 8)), try_cast(outstanding_debt_amt AS DECIMAL(38, 8)),
                           try_cast(payments_amt AS DECIMAL(38, 8)), bill_seq::VARCHAR, try_cast(bill_version AS BIGINT)
                    FROM {source} WHERE {account_column} = ? AND bill_dtm BETWEEN ? AND ?
                    LIMIT 25001
                """
            else:
                sql = f"""
                    SELECT bill_dtm, product_serial_num, payment_due_dtm, balance_fwd_amt,
                           invoice_net_amt, outstanding_debt_amt, payments_amt
                    FROM {source} WHERE account_no = ? AND bill_dtm BETWEEN ? AND ? LIMIT 25001
                """
            rows.extend(self.db.execute(sql, [*parameters, account, start, end]).fetchall())
        return rows

    @staticmethod
    def _month_end(month: str) -> datetime:
        year, number = map(int, month.split("-"))
        return datetime.combine(date(year, number, monthrange(year, number)[1]), time.max)
