import duckdb

from scripts.make_synthetic_financial import BILLING, CREDIT, generate
from scripts.profile_financial_datasets import inspect, overlap


def test_profiler_output_has_counts_and_no_customer_identifiers(tmp_path):
    root = tmp_path / "source"
    generate(root)
    billing = root / BILLING / "DIM_BILL_2026_masked.csv"
    credit = root / CREDIT / "CCW_BA_JUNE_2026_masked.parquet"
    with duckdb.connect() as db:
        found = inspect(db, billing, "%m/%d/%Y")
        assert found["identifiers"]["account_no"]["with_leading_zero"] > 0
        assert found["account_dates_with_matching_money_on_multiple_products"] == 6
        assert found["within_file_relationships"]["account_no:product_serial_num"]["observed"] == "many-to-many"
        assert "000123" not in repr(found)
        assert overlap(db, billing, credit) == (3, 0, 0)
