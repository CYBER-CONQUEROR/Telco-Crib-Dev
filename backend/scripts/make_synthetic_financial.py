import argparse
import csv
from pathlib import Path

import duckdb

from app.services.dataset_validation_service import BILLING_COLUMNS

BILLING = "Billing data"
CREDIT = "Credit_Details"


def billing_file(path, rows):
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(BILLING_COLUMNS)
        writer.writerows(rows)


def credit_file(path, rows):
    with duckdb.connect() as db:
        db.execute("""
            CREATE TABLE ba(cr_number VARCHAR, account_number VARCHAR, credit_score DECIMAL(16,5),
                            credit_rank INTEGER)
        """)
        db.executemany("INSERT INTO ba VALUES (?, ?, ?, ?)", rows)
        db.table("ba").write_parquet(str(path))


def generate(root: Path):
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    for directory in (BILLING, CREDIT, "customer-insights"):
        (root / directory).mkdir()
    billing_file(root / BILLING / "DIM_BILL_2024_masked.csv", [
        ("090", "000123", "12/01/2024", "12/20/2024", 200, 900, 800, 800),
    ])
    rows = []
    for month, invoice in enumerate((1000, 2000, 3000, 1000, 2000, 3000), 1):
        for product in ("0010", "0011"):
            rows.append((product, "000123", f"{month}/1/2026", f"{month}/20/2026",
                         2000 if month == 1 else 9999, invoice, 9000, 3000 if month == 6 else 2000))
    rows.append(("0012", "000124", "6/1/2026", "6/20/2026", 0, 1800, 0, 1800))
    rows.append(("0010", "999999", "6/1/2026", "6/20/2026", 0, 1800, 0, 1800))
    billing_file(root / BILLING / "DIM_BILL_2026_masked.csv", rows)
    credit_file(root / CREDIT / "CCW_BA_JANUARY_2026_masked.parquet", [
        ("CR-001", "000123", 0, 7),
    ])
    credit_file(root / CREDIT / "CCW_BA_JUNE_2026_masked.parquet", [
        ("CR-001", "000123", "48.125", 2),
        ("CR-001", "000123", "48.125", 2),
        ("CR-001", "000124", "39.125", 3),
        ("CR-001", "999999", 60, 1),
    ])
    credit_file(root / CREDIT / "CCW_BA_AUGUST_2026_masked.parquet", [
        ("CR-001", "000123", 52, 1),
    ])
    with duckdb.connect() as db:
        db.sql("SELECT 'CR-001' AS synthetic_ref").write_parquet(
            str(root / CREDIT / "CCW_CR_JUNE_2026_masked.parquet")
        )
    (root / "customer-insights" / "customer_insights.csv").write_text(
        "synthetic_ref,synthetic_value\nCR-001,fixture\n", encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic financial CSV and Parquet fixtures.")
    parser.add_argument("directory", type=Path)
    generate(parser.parse_args().directory)


if __name__ == "__main__":
    main()
