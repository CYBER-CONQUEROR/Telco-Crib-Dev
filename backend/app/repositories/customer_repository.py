from datetime import date, datetime, time
from calendar import monthrange

from app.services.dataset_validation_service import BILLING_COLUMNS, CSV, PARQUET


def _paths(artifacts):
    return [str(item.path) for item in artifacts]


class CustomerRepository:
    def __init__(self, db, billing, credit, direct_settings=None):
        self.db = db
        self.billing = billing
        self.credit = credit
        self.direct_settings = direct_settings

    def _billing_source(self, artifacts, *, include_dates=False, include_amounts=False):
        paths = _paths(artifacts)
        if self.direct_settings is None:
            return PARQUET, [paths]
        fields = ["trim(account_no) AS account_no", "nullif(trim(product_serial_num), '') AS product_serial_num"]
        parameters = []
        if include_dates:
            fields.append("strptime(nullif(trim(bill_dtm), ''), ?) AS bill_dtm")
            parameters.append(self.direct_settings.billing_date_format)
        if include_amounts:
            fields.append("strptime(nullif(trim(payment_due_dtm), ''), ?) AS payment_due_dtm")
            parameters.append(self.direct_settings.billing_due_date_format)
            fields.extend(f"CAST(NULLIF(TRIM({column}), '') AS DECIMAL(38, 8)) AS {column}"
                          for column in BILLING_COLUMNS[4:])
        return f"(SELECT {', '.join(fields)} FROM {CSV})", [*parameters, paths]

    def account_exists(self, account: str) -> bool:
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
        if not self.billing:
            return []
        cutoff = self._month_end(as_of) if as_of else None
        source, parameters = self._billing_source(self.billing, include_dates=True)
        account_filter = "AND account_no IN (SELECT unnest(?::VARCHAR[]))" if allowed is not None else ""
        account_parameters = [list(allowed)] if allowed is not None else []
        return [row[0] for row in self.db.execute(f"""
            SELECT DISTINCT account_no FROM {source}
            WHERE product_serial_num = ?
              {account_filter}
              AND (?::TIMESTAMP IS NULL OR bill_dtm <= ?::TIMESTAMP)
            ORDER BY account_no LIMIT 51
        """, [*parameters, identifier, *account_parameters, cutoff, cutoff]).fetchall()]

    def credit_record(self, account: str, as_of: str | None):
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
        eligible = [item for item in self.billing if set(months).intersection(item.months)]
        if not eligible:
            return []
        source, parameters = self._billing_source(eligible, include_dates=True, include_amounts=True)
        return self.db.execute(f"""
            SELECT bill_dtm, product_serial_num, payment_due_dtm, balance_fwd_amt,
                   invoice_net_amt, outstanding_debt_amt, payments_amt
            FROM {source} WHERE account_no = ? AND bill_dtm BETWEEN ? AND ?
            LIMIT 25001
        """, [*parameters, account, date.fromisoformat(months[0] + "-01"),
              self._month_end(months[-1])]).fetchall()

    @staticmethod
    def _month_end(month: str) -> datetime:
        year, number = map(int, month.split("-"))
        return datetime.combine(date(year, number, monthrange(year, number)[1]), time.max)
