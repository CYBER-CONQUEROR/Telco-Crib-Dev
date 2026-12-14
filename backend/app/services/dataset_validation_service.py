from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

BILLING_COLUMNS = (
    "product_serial_num", "account_no", "bill_dtm", "payment_due_dtm", "balance_fwd_amt",
    "invoice_net_amt", "outstanding_debt_amt", "payments_amt",
)
BA_COLUMNS = ("cr_number", "account_number", "credit_score", "credit_rank")
CSV = "read_csv(?, header=true, all_varchar=true, strict_mode=true, delim=',')"
PARQUET = "read_parquet(?)"


class FinancialDataInvalid(ValueError):
    pass


@contextmanager
def connection(settings, spill: Path):
    with TemporaryDirectory(dir=spill) as temp:
        with duckdb.connect(":memory:", config={
            "threads": "2", "memory_limit": settings.duckdb_memory_limit,
            "temp_directory": temp, "max_temp_directory_size": "10GB",
            "autoload_known_extensions": "false", "autoinstall_known_extensions": "false",
            "preserve_insertion_order": "false",
        }) as db:
            yield db


def csv_to_billing(db, source: Path, destination: Path, settings) -> tuple[str, ...]:
    columns = db.execute(f"DESCRIBE SELECT * FROM {CSV}", [str(source)]).fetchall()
    names = {column[0] for column in columns}
    if not set(BILLING_COLUMNS) <= names:
        raise FinancialDataInvalid("billing_schema_mismatch")
    amounts = BILLING_COLUMNS[4:]
    # Source columns come exclusively from the fixed schema above.
    decimals = ", ".join(f"CAST(NULLIF(TRIM({col}), '') AS DECIMAL(38, 8)) AS {col}" for col in amounts)
    db.execute(f"""
        CREATE TEMP TABLE normalized AS
        SELECT trim(account_no) AS account_no, nullif(trim(product_serial_num), '') AS product_serial_num,
            strptime(nullif(trim(bill_dtm), ''), ?)::TIMESTAMP AS bill_dtm,
            strptime(nullif(trim(payment_due_dtm), ''), ?)::TIMESTAMP AS payment_due_dtm,
            {decimals}
        FROM {CSV}
    """, [settings.billing_date_format, settings.billing_due_date_format, str(source)])
    count, invalid = db.execute("""
        SELECT count(*), count(*) FILTER (
            WHERE account_no IS NULL OR account_no = '' OR bill_dtm IS NULL
                OR year(bill_dtm) NOT BETWEEN 1 AND 9999
        ) FROM normalized
    """).fetchone()
    if not count or invalid:
        raise FinancialDataInvalid("billing_invalid_identifiers_or_dates")
    months = db.execute("""
        SELECT DISTINCT strftime(bill_dtm, '%Y-%m') FROM normalized ORDER BY 1
    """).fetchall()
    db.sql("SELECT * FROM normalized ORDER BY account_no, bill_dtm, product_serial_num").write_parquet(
        str(destination), compression="zstd", row_group_size=32768,
    )
    return tuple(month for (month,) in months)


def validate_other(db, file: Path, kind: str):
    reader = CSV if kind == "insights" else PARQUET
    columns = {row[0]: row[1] for row in db.execute(
        f"DESCRIBE SELECT * FROM {reader}", [str(file)]
    ).fetchall()}
    if kind == "BA":
        if not set(BA_COLUMNS) <= columns.keys():
            raise FinancialDataInvalid("ba_schema_mismatch")
        if any(columns[name] != "VARCHAR" for name in ("account_number", "cr_number")):
            raise FinancialDataInvalid("ba_identifier_type_mismatch")
        if not columns["credit_score"].startswith(("DECIMAL", "FLOAT", "DOUBLE", "TINYINT", "SMALLINT",
                                                   "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT",
                                                   "UINTEGER", "UBIGINT", "UHUGEINT")):
            raise FinancialDataInvalid("ba_credit_score_type_mismatch")
        rank_type = columns["credit_rank"]
        if rank_type != "VARCHAR" and not rank_type.startswith((
            "DECIMAL", "FLOAT", "DOUBLE", "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT",
            "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT",
        )):
            raise FinancialDataInvalid("ba_credit_rank_type_mismatch")
    if not columns or not db.execute(f"SELECT 1 FROM {reader} LIMIT 1", [str(file)]).fetchone():
        raise FinancialDataInvalid("dataset_empty")
