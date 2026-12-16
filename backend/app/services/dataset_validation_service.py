
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb


# Billing Parquet file required columns
BILLING_COLUMNS = (
    "dimension_key",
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

# Credit Score / Credit Rank columns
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


def validate_billing_parquet(db, source) -> tuple[str, ...]:
    """
    Validate a billing Parquet file and return available billing months.
    Works with both local Parquet paths and S3 Parquet URIs.
    """

    columns = db.execute(
        f"DESCRIBE SELECT * FROM {PARQUET}",
        [str(source)],
    ).fetchall()

    names = {column[0] for column in columns}

    missing = set(BILLING_COLUMNS) - names

    if missing:
        raise FinancialDataInvalid(
            "billing_schema_mismatch"
        )

    # Check whether the file contains records and valid account/date values.
    count, invalid = db.execute(
        f"""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (
                WHERE account_no IS NULL
                    OR TRIM(CAST(account_no AS VARCHAR)) = ''
                    OR TRY_CAST(bill_dtm AS TIMESTAMP) IS NULL
            )
        FROM {PARQUET}
        """,
        [str(source)],
    ).fetchone()

    if count == 0:
        raise FinancialDataInvalid("dataset_empty")

    if invalid > 0:
        raise FinancialDataInvalid(
            "billing_invalid_identifiers_or_dates"
        )

    # Validate numeric billing columns.
    numeric_columns = (
        "balance_fwd_amt",
        "invoice_net_amt",
        "outstanding_debt_amt",
        "payments_amt",
    )

    for column in numeric_columns:
        invalid_count = db.execute(
            f"""
            SELECT COUNT(*)
            FROM {PARQUET}
            WHERE {column} IS NOT NULL
              AND TRY_CAST({column} AS DECIMAL(38, 8)) IS NULL
            """,
            [str(source)],
        ).fetchone()[0]

        if invalid_count > 0:
            raise FinancialDataInvalid(
                "billing_numeric_value_invalid"
            )

    # Detect available billing months.
    rows = db.execute(
        f"""
        SELECT DISTINCT
            STRFTIME(
                TRY_CAST(bill_dtm AS TIMESTAMP),
                '%Y-%m'
            ) AS billing_month
        FROM {PARQUET}
        ORDER BY billing_month
        """,
        [str(source)],
    ).fetchall()

    months = tuple(
        month for (month,) in rows if month is not None
    )

    if not months:
        raise FinancialDataInvalid(
            "billing_months_not_found"
        )

    return months


def validate_other(db, file, kind: str):
    """
    Validate Credit Score / Credit Rank Parquet files
    and customer insights CSV files.
    """

    reader = CSV if kind == "insights" else PARQUET

    columns = {
        row[0]: row[1]
        for row in db.execute(
            f"DESCRIBE SELECT * FROM {reader}",
            [str(file)],
        ).fetchall()
    }

    if not columns:
        raise FinancialDataInvalid("dataset_empty")

    if kind == "BA":

        if not set(BA_COLUMNS) <= columns.keys():
            raise FinancialDataInvalid(
                "ba_schema_mismatch"
            )

        if any(
            columns[name] != "VARCHAR"
            for name in ("account_number", "cr_number")
        ):
            raise FinancialDataInvalid(
                "ba_identifier_type_mismatch"
            )

        numeric_types = (
            "DECIMAL",
            "FLOAT",
            "DOUBLE",
            "TINYINT",
            "SMALLINT",
            "INTEGER",
            "BIGINT",
            "HUGEINT",
            "UTINYINT",
            "USMALLINT",
            "UINTEGER",
            "UBIGINT",
            "UHUGEINT",
        )

        if not columns["credit_score"].startswith(numeric_types):
            raise FinancialDataInvalid(
                "ba_credit_score_type_mismatch"
            )

        rank_type = columns["credit_rank"]

        if (
            rank_type != "VARCHAR"
            and not rank_type.startswith(numeric_types)
        ):
            raise FinancialDataInvalid(
                "ba_credit_rank_type_mismatch"
            )

    has_data = db.execute(
        f"SELECT 1 FROM {reader} LIMIT 1",
        [str(file)],
    ).fetchone()

    if not has_data:
        raise FinancialDataInvalid("dataset_empty")
