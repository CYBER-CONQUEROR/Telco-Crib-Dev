import argparse
import json
from itertools import combinations
from pathlib import Path

import duckdb

from app.services.dataset_validation_service import BILLING_COLUMNS, CSV, PARQUET

IDENTIFIERS = ("cr_number", "account_number", "account_no", "product_serial_num")


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def inspect(db, path: Path, date_format: str):
    reader = CSV if path.suffix.lower() == ".csv" else PARQUET
    with db.cursor() as cursor:
        # A view via a relation keeps source paths out of SQL strings and avoids copying data.
        if reader == CSV:
            cursor.read_csv(str(path), header=True, all_varchar=True, strict_mode=True, delimiter=",").create_view("profile_input")
        else:
            cursor.read_parquet(str(path)).create_view("profile_input")
        schema = cursor.execute("DESCRIBE profile_input").fetchall()
        columns = [row[0] for row in schema]
        rows = cursor.execute("SELECT count(*) FROM profile_input").fetchone()[0]
        distinct = cursor.execute("SELECT count(*) FROM (SELECT DISTINCT * FROM profile_input)").fetchone()[0]
        stats = cursor.execute("SELECT " + ", ".join(
            f"count(*) FILTER (WHERE {quoted(column)} IS NULL)" for column in columns
        ) + " FROM profile_input").fetchone()
        identities = {}
        for column in IDENTIFIERS:
            if column in columns:
                field = quoted(column)
                identities[column] = dict(zip(
                    ("distinct_nonblank", "blank_or_null", "with_leading_zero"),
                    cursor.execute(f"""
                        SELECT count(DISTINCT nullif(trim({field}::VARCHAR), '')),
                            count(*) FILTER (WHERE nullif(trim({field}::VARCHAR), '') IS NULL),
                            count(*) FILTER (WHERE {field}::VARCHAR ~ '0[0-9]+')
                        FROM profile_input
                    """).fetchone(),
                ))
        relations = {}
        for left, right in combinations(IDENTIFIERS, 2):
            if left in columns and right in columns:
                bounds = [
                    cursor.execute(f"""
                        SELECT coalesce(max(n), 0) FROM (
                            SELECT count(DISTINCT {quoted(y)}) AS n FROM profile_input
                            WHERE {quoted(x)} IS NOT NULL AND {quoted(y)} IS NOT NULL GROUP BY {quoted(x)}
                        )
                    """).fetchone()[0] for x, y in ((left, right), (right, left))
                ]
                relations[f"{left}:{right}"] = {
                    "max_right_per_left": bounds[0], "max_left_per_right": bounds[1],
                    "observed": "many-to-many" if min(bounds) > 1 else "one-to-many" if bounds[0] > 1
                    else "many-to-one" if bounds[1] > 1 else "one-to-one" if min(bounds) else "no_pairs",
                }
        result = {
            "columns": [{"name": row[0], "reported_type": row[1], "null_count": nulls,
                         "null_fraction": nulls / rows if rows else None}
                        for row, nulls in zip(schema, stats, strict=True)],
            "rows": rows, "duplicate_rows": rows - distinct,
            "identifiers": identities, "within_file_relationships": relations,
        }
        if "bill_dtm" in columns:
            result["billing_periods"] = cursor.execute("""
                SELECT strftime(try_strptime(bill_dtm::VARCHAR, ?), '%Y-%m') AS billing_month, count(*) AS records
                FROM profile_input GROUP BY 1 ORDER BY 1
            """, [date_format]).fetchall()
        if set(BILLING_COLUMNS) <= set(columns):
            result["money_signs"] = {}
            for name in BILLING_COLUMNS[4:]:
                ref = quoted(name)
                result["money_signs"][name] = dict(zip(
                    ("negative", "zero", "positive", "unparseable_nonnull"),
                    cursor.execute(f"""
                        SELECT count(*) FILTER (WHERE n < 0), count(*) FILTER (WHERE n = 0),
                            count(*) FILTER (WHERE n > 0), count(*) FILTER (WHERE n IS NULL AND raw IS NOT NULL)
                        FROM (SELECT try_cast({ref} AS DECIMAL(38,8)) n, {ref} raw FROM profile_input)
                    """).fetchone(),
                ))
            result["account_dates_with_matching_money_on_multiple_products"] = cursor.execute("""
                SELECT count(*) FROM (
                    SELECT account_no, bill_dtm, payment_due_dtm, balance_fwd_amt, invoice_net_amt,
                           outstanding_debt_amt, payments_amt
                    FROM profile_input GROUP BY ALL HAVING count(DISTINCT product_serial_num) > 1
                )
            """).fetchone()[0]
        return result


def overlap(db, billing: Path, credit: Path):
    return db.execute(f"""
        WITH billing AS (SELECT DISTINCT trim(account_no) AS id FROM {CSV} WHERE account_no IS NOT NULL),
             credit AS (SELECT DISTINCT account_number AS id FROM {PARQUET} WHERE account_number IS NOT NULL)
        SELECT count(*) FILTER (WHERE billing.id IS NOT NULL AND credit.id IS NOT NULL),
               count(*) FILTER (WHERE credit.id IS NULL),
               count(*) FILTER (WHERE billing.id IS NULL)
        FROM billing FULL JOIN credit USING (id)
    """, [str(billing), str(credit)]).fetchone()


def main():
    parser = argparse.ArgumentParser(description="Report aggregate profiles without printing customer records.")
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--date-format", default="%m/%d/%Y")
    parser.add_argument("--memory-limit", default="512MB")
    parser.add_argument("--temp-dir", type=Path, required=True)
    parser.add_argument("--overlap", nargs=2, type=Path, metavar=("RAW_BILLING_CSV", "BA_PARQUET"))
    args = parser.parse_args()
    from app.services.dataset_sync_service import private_directory, object_period

    spill = private_directory(args.temp_dir)
    with duckdb.connect(config={
        "memory_limit": args.memory_limit, "temp_directory": str(spill), "max_temp_directory_size": "10GB",
        "threads": "2", "autoinstall_known_extensions": "false", "autoload_known_extensions": "false",
    }) as db:
        report = []
        for file in args.files:
            try:
                profile = inspect(db, file, args.date_format)
            except (duckdb.Error, OSError):
                profile = {"status": "unreadable_or_invalid_schema"}
            period = next((period for kind in ("BA", "CR") if
                           (period := object_period(file.name, "", kind, ""))), None)
            report.append({"file": file.name, "credit_snapshot": period, "profile": profile})
        result = {"files": report}
        if args.overlap:
            try:
                result["ba_billing_account_overlap"] = dict(zip(
                    ("matched", "billing_only", "credit_only"), overlap(db, *args.overlap), strict=True
                ))
            except (duckdb.Error, OSError):
                result["ba_billing_account_overlap"] = {"status": "unreadable_or_invalid_schema"}
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
