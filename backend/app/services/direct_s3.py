from contextlib import contextmanager
from datetime import UTC, datetime

import duckdb

from app.services.dataset_sync_service import Artifact, DatasetIndex, Snapshot, object_period
from app.services.dataset_validation_service import BILLING_COLUMNS, CSV, FinancialDataInvalid, PARQUET, validate_other


def _sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


@contextmanager
def direct_connection(settings):
    config = {
        "threads": "2",
        "memory_limit": settings.duckdb_memory_limit,
        "temp_directory": "",
        "max_temp_directory_size": "0B",
        "enable_external_file_cache": "false",
        "autoload_known_extensions": "false",
        "autoinstall_known_extensions": "false",
        "preserve_insertion_order": "false",
    }
    if settings.duckdb_extension_directory:
        config["extension_directory"] = str(settings.duckdb_extension_directory)
    scope = _sql_string(f"s3://{settings.s3_bucket_name}/")
    region = _sql_string(settings.aws_region)
    profile = f", CHAIN 'config', PROFILE {_sql_string(settings.aws_profile)}" if settings.aws_profile else ""
    with duckdb.connect(":memory:", config=config) as db:
        db.execute("LOAD httpfs")
        db.execute("LOAD aws")
        db.execute("SET enable_server_cert_verification = true")
        db.execute("SET s3_url_compatibility_mode = true")
        db.execute(f"""
            CREATE TEMPORARY SECRET financial_s3 (
                TYPE s3, PROVIDER credential_chain, REGION {region}, SCOPE {scope}{profile}
            )
        """)
        yield db


class DirectDatasetIndex(DatasetIndex):
    def _refresh(self, kind: str):
        prefix = self.prefix(kind)
        planned = []
        for source in self.source.list(prefix):
            period = object_period(source.key, prefix, kind, self.settings.s3_customer_insights_key, billing_parquet=True)
            if period is not None:
                planned.append((source, period))
        if len({period for _, period in planned}) != len(planned):
            raise FinancialDataInvalid("duplicate_dataset_period")
        previous = self.snapshots.get(kind)
        known = {item.source: item for item in previous.objects} if previous else {}
        if any(source not in known for source, _ in planned):
            with direct_connection(self.settings) as db:
                for source, period in planned:
                    if source not in known:
                        known[source] = self._inspect(db, kind, source, period)
        objects = tuple(known[source] for source, _ in sorted(planned, key=lambda pair: pair[1]))
        with self.state_lock:
            self.snapshots[kind] = Snapshot(objects, datetime.now(UTC), self.clock())
            self.errors.pop(kind, None)

    def _failure(self, kind: str, reason: str):
        # Remote keys are mutable. A failed refresh cannot confirm the prior contents.
        with self.state_lock:
            self.snapshots.pop(kind, None)
        super()._failure(kind, reason)

    def _uri(self, key: str) -> str:
        return f"s3://{self.settings.s3_bucket_name}/{key}"

    def _inspect(self, db, kind, source, period):
        if source.size <= 0:
            raise FinancialDataInvalid("dataset_empty")
        uri = self._uri(source.key)
        months = self._billing_months(db, uri) if kind == "billing" else ()
        if kind != "billing":
            validate_other(db, uri, kind)
        return Artifact(source, source.fingerprint("s3_direct"), uri, period, months)

    def _billing_months(self, db, uri):
        csv = uri.lower().endswith(".csv")
        reader = CSV if csv else PARQUET
        required = set(BILLING_COLUMNS) if csv else {
            "account_no", "bill_dtm", "payment_due_dtm", "bill_settled_dtm", "bill_seq", "bill_version",
            "invoice_no", "balance_fwd_amt", "invoice_net_amt", "outstanding_debt_amt", "payments_amt",
        }
        names = {row[0] for row in db.execute(f"DESCRIBE SELECT * FROM {reader}", [uri]).fetchall()}
        if not required <= names:
            raise FinancialDataInvalid("billing_schema_mismatch")
        bill_date = "strptime(nullif(trim(bill_dtm), ''), ?)::DATE" if csv else "try_cast(bill_dtm AS DATE)"
        params = [self.settings.billing_date_format, uri] if csv else [uri]
        rows = db.execute(f"""
            SELECT DISTINCT CASE WHEN account_no <> '' AND year(bill_date) BETWEEN 1 AND 9999
                THEN strftime(bill_date, '%Y-%m') END AS month
            FROM (SELECT trim(account_no) account_no, {bill_date} bill_date FROM {reader})
            ORDER BY month
        """, params).fetchall()
        if not rows or any(month is None for (month,) in rows):
            raise FinancialDataInvalid("billing_invalid_identifiers_or_dates")
        return tuple(month for (month,) in rows)
