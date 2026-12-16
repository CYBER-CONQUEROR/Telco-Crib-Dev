
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

# Required columns in the new billing Parquet files
BILLING_COLUMNS = (
    "account_no",
    "bill_seq",
    "bill_version",
    "invoice_no",
    "bill_status",
    "bill_dtm",
    "payment_due_dtm",
    "balance_fwd_amt",
    "invoice_net_amt",
    "outstanding_debt_amt",
    "payments_amt",
    "bill_settled_dtm",
)

BA_COLUMNS = (
    "cr_number",
    "account_number",
    "credit_score",
    "credit_rank",
)

CSV = "read_csv(?, header=true, all_varchar=true, strict_mode=true, delim=',')"
PARQUET = "read_parquet(?)"


class FinancialDataInvalid(ValueError):
    pass


@contextmanager
def connection(settings, spill: Path):
    with TemporaryDirectory(dir=spill) as temp:
        with duckdb.connect(
            ":memory:",
            config={
                "threads": "2",
                "memory_limit": settings.duckdb_memory_limit,
                "temp_directory": temp,
                "max_temp_directory_size": "10GB",
                "autoload_known_extensions": "false",
                "autoinstall_known_extensions": "false",
                "preserve_insertion_order": "false",
            },
        ) as db:
            yield db


def validate_billing_parquet(db, source: Path | str) -> tuple[str, ...]:
    """Validate the new billing Parquet schema and return available months."""

    columns = {
        row[0]
        for row in db.execute(
            f"DESCRIBE SELECT * FROM {PARQUET}", [str(source)]
        ).fetchall()
    }

    if not set(BILLING_COLUMNS).issubset(columns):
        raise FinancialDataInvalid("billing_schema_mismatch")

    result = db.execute(
        f"""
        SELECT
            COUNT(*) AS total_rows,
            COUNT(*) FILTER (
                WHERE account_no IS NULL
                   OR TRIM(CAST(account_no AS VARCHAR)) = ''
                   OR TRY_CAST(bill_dtm AS TIMESTAMP) IS NULL
            ) AS invalid_rows
        FROM {PARQUET}
        """,
        [str(source)],
    ).fetchone()

    total_rows, invalid_rows = result

    if not total_rows:
        raise FinancialDataInvalid("dataset_empty")

    if invalid_rows:
        raise FinancialDataInvalid(
            "billing_invalid_identifiers_or_dates"
        )

    months = db.execute(
        f"""
        SELECT DISTINCT
            STRFTIME(TRY_CAST(bill_dtm AS TIMESTAMP), '%Y-%m') AS month
        FROM {PARQUET}
        ORDER BY month
        """,
        [str(source)],
    ).fetchall()

    if not months or any(month is None for (month,) in months):
        raise FinancialDataInvalid("billing_invalid_dates")

    return tuple(month for (month,) in months)


def validate_other(db, file: Path | str, kind: str):
    reader = CSV if kind == "insights" else PARQUET

    columns = {
        row[0]: row[1]
        for row in db.execute(
            f"DESCRIBE SELECT * FROM {reader}", [str(file)]
        ).fetchall()
    }

    if kind == "BA":
        if not set(BA_COLUMNS).issubset(columns):
            raise FinancialDataInvalid("ba_schema_mismatch")

        if any(
            columns[name] != "VARCHAR"
            for name in ("account_number", "cr_number")
        ):
            raise FinancialDataInvalid(
                "ba_identifier_type_mismatch"
            )

        numeric_types = (
            "DECIMAL", "FLOAT", "DOUBLE", "TINYINT",
            "SMALLINT", "INTEGER", "BIGINT", "HUGEINT",
            "UTINYINT", "USMALLINT", "UINTEGER",
            "UBIGINT", "UHUGEINT",
        )

        if not columns["credit_score"].startswith(numeric_types):
            raise FinancialDataInvalid(
                "ba_credit_score_type_mismatch"
            )

        rank_type = columns["credit_rank"]

        if rank_type != "VARCHAR" and not rank_type.startswith(
            numeric_types
        ):
            raise FinancialDataInvalid(
                "ba_credit_rank_type_mismatch"
            )

    if not columns or not db.execute(
        f"SELECT 1 FROM {reader} LIMIT 1", [str(file)]
    ).fetchone():
        raise FinancialDataInvalid("dataset_empty")
