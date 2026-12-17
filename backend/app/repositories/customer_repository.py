from datetime import date, datetime, time
from calendar import monthrange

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

    def _billing_source(self, artifacts, *, include_dates=False, include_amounts=False):
        paths = _paths(artifacts)
        if self.direct_settings is None:
            return PARQUET, [paths]
        fields = ["trim(account_no) AS account_no", "CAST(invoice_no AS VARCHAR) AS invoice_no"]
        if include_dates:
            fields.extend(["try_cast(bill_dtm AS TIMESTAMP) AS bill_dtm", "try_cast(payment_due_dtm AS TIMESTAMP) AS payment_due_dtm", "try_cast(bill_settled_dtm AS TIMESTAMP) AS bill_settled_dtm"])
        if include_amounts:
            fields.extend(f"try_cast({column} AS DECIMAL(38, 8)) AS {column}"
                          for column in ("balance_fwd_amt", "invoice_net_amt", "outstanding_debt_amt", "payments_amt"))
            fields.extend(["CAST(bill_seq AS VARCHAR) AS bill_seq", "CAST(bill_version AS VARCHAR) AS bill_version"])
        return f"(SELECT {', '.join(fields)} FROM {PARQUET})", [paths]

    def account_exists(self, account: str) -> bool:
        if self.local_duckdb:
            return bool(self.db.execute("""
                SELECT 1 FROM billing_records WHERE account_no = ?
                UNION ALL
                SELECT 1 FROM account_credit_latest WHERE account_number = ?
                LIMIT 1
            """, [account, account]).fetchone())
        if self.direct_settings and self.credit_record(account, None)[1]:
            return True
        if self.billing:
            source, parameters = self._billing_source(self.billing)
            if self.db.execute(f"""
                SELECT 1 FROM {source} WHERE account_no = ? LIMIT 1
            """, [*parameters, account]).fetchone():
                return True
        return self.direct_settings is None and bool(self.credit_record(account, None)[1])

    def resolve_cr(self, identifier: str, allowed: tuple[str, ...] | None, as_of: str | None) -> list[str]:
        if self.local_duckdb:
            cutoff = as_of or "9999-12"
            account_filter = "AND account_number IN (SELECT unnest(?::VARCHAR[]))" if allowed is not None else ""
            params = [cutoff + "-01", identifier]
            if allowed is not None:
                params.append(list(allowed))
            return [row[0] for row in self.db.execute(f"""
                WITH latest AS (
                    SELECT MAX(snapshot_month) AS month
                    FROM account_credit_monthly
                    WHERE snapshot_month <= CAST(? AS DATE)
                )
                SELECT account_number
                FROM account_credit_monthly, latest
                WHERE snapshot_month = latest.month AND cr_number = ?
                  AND account_number <> '' {account_filter}
                GROUP BY account_number
                ORDER BY account_number LIMIT 51
            """, params).fetchall()]
        applicable = [item for item in self.credit if as_of is None or item.period <= as_of]
        if not applicable:
            return []
        # Resolve a current relationship from the newest applicable BA period.
        newest = applicable[-1]
        if allowed is None:
            return [row[0] for row in self.db.execute("""
                WITH ba AS NOT MATERIALIZED (
                    SELECT account_number, cr_number FROM read_parquet(?)
                )
                SELECT account_number FROM ba
                WHERE account_number <> ''
                  AND account_number IN (SELECT account_number FROM ba WHERE cr_number = ?)
                GROUP BY account_number
                HAVING count(DISTINCT cr_number) = 1
                   AND count(*) FILTER (WHERE cr_number IS NULL) = 0
                ORDER BY account_number LIMIT 51
            """, [str(newest.path), identifier]).fetchall()]
        return [row[0] for row in self.db.execute("""
            SELECT account_number FROM read_parquet(?)
            WHERE account_number IN (SELECT unnest(?::VARCHAR[]))
            GROUP BY account_number
            HAVING count(DISTINCT cr_number) = 1
               AND count(*) FILTER (WHERE cr_number IS NULL) = 0
               AND min(cr_number) = ?
            ORDER BY account_number LIMIT 51
        """, [str(newest.path), list(allowed), identifier]).fetchall()]

    def resolve_product(self, identifier: str, allowed: tuple[str, ...] | None, as_of: str | None) -> list[str]:
        if self.local_duckdb:
            cutoff = self._month_end(as_of) if as_of else datetime.max
            account_filter = "AND account_no IN (SELECT unnest(?::VARCHAR[]))" if allowed is not None else ""
            params = [identifier]
            if allowed is not None:
                params.append(list(allowed))
            params.append(cutoff)
            return [row[0] for row in self.db.execute(f"""
                SELECT DISTINCT account_no FROM billing_records
                WHERE product_serial_num = ? {account_filter}
                  AND bill_dtm <= ?
                ORDER BY account_no LIMIT 51
            """, params).fetchall()]

    def credit_record(self, account: str, as_of: str | None):
        if self.local_duckdb:
            cutoff = as_of or "9999-12"
            rows = self.db.execute("""
                SELECT DISTINCT snapshot_month, credit_score, credit_rank, cr_number
                FROM account_credit_monthly
                WHERE account_number = ? AND snapshot_month <= CAST(? AS DATE)
                ORDER BY snapshot_month DESC
                LIMIT 2
            """, [account, cutoff + "-01"]).fetchall()
            if not rows:
                return None, []
            snapshot_month = rows[0][0]
            item = next((candidate for candidate in reversed(self.credit)
                         if candidate.period == snapshot_month.strftime("%Y-%m")), None)
            records = [(row[1], row[2], row[3]) for row in rows if row[0] == snapshot_month]
            return item, records
        for item in reversed(self.credit):
            if as_of and item.period > as_of:
                continue
            records = self.db.execute("""
                SELECT DISTINCT credit_score, credit_rank, cr_number
                FROM read_parquet(?) WHERE account_number = ? LIMIT 2
            """, [str(item.path), account]).fetchall()
            if records:
                return item, records
        return None, []

    def billing_rows(self, account: str, months: tuple[str, ...]):
        if self.local_duckdb:
            if not months:
                return []
            return self.db.execute("""
                SELECT
                    bill_dtm,
                    invoice_no,
                    payment_due_dtm,
                    bill_settled_dtm,
                    TRY_CAST(balance_fwd_amt AS DECIMAL(38, 8)),
                    TRY_CAST(invoice_net_amt AS DECIMAL(38, 8)),
                    TRY_CAST(outstanding_debt_amt AS DECIMAL(38, 8)),
                    TRY_CAST(payments_amt AS DECIMAL(38, 8)),
                    CAST(bill_seq AS VARCHAR),
                    CAST(bill_version AS VARCHAR)
                FROM billing_records
                WHERE account_no = ?
                  AND bill_dtm >= CAST(? AS DATE)
                  AND bill_dtm < CAST(? AS DATE) + INTERVAL '1 MONTH'
                ORDER BY bill_dtm, bill_seq, bill_version, invoice_no
                LIMIT 25001
            """, [account, date.fromisoformat(months[0] + "-01"),
                  date.fromisoformat(months[-1] + "-01")]).fetchall()
        eligible = [item for item in self.billing if set(months).intersection(item.months)]
        if not eligible:
            return []
        if self.direct_settings is not None:
            source, parameters = self._billing_source(eligible, include_dates=True, include_amounts=True)
            return self.db.execute(f"""
                SELECT bill_dtm, invoice_no, payment_due_dtm, bill_settled_dtm,
                       balance_fwd_amt, invoice_net_amt, outstanding_debt_amt,
                       payments_amt, bill_seq, bill_version
                FROM {source}
                WHERE account_no = ? AND bill_dtm BETWEEN ? AND ?
                ORDER BY bill_dtm, bill_seq, bill_version, invoice_no LIMIT 25001
            """, [*parameters, account, date.fromisoformat(months[0] + "-01"),
                  self._month_end(months[-1])]).fetchall()
        source, parameters = self._billing_source(eligible, include_dates=True, include_amounts=True)
        return self.db.execute(f"""
            SELECT bill_dtm, product_serial_num, payment_due_dtm, balance_fwd_amt,
                   invoice_net_amt, outstanding_debt_amt, payments_amt
            FROM {source} WHERE account_no = ? AND bill_dtm BETWEEN ? AND ? LIMIT 25001
        """, [*parameters, account, date.fromisoformat(months[0] + "-01"),
              self._month_end(months[-1])]).fetchall()

    @staticmethod
    def _month_end(month: str) -> datetime:
        year, number = map(int, month.split("-"))
        return datetime.combine(date(year, number, monthrange(year, number)[1]), time.max)
