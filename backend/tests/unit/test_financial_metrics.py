from datetime import datetime
from decimal import Decimal

import pytest

from app.services.analytics_service import (
    BillingMonth, account_months, bill_cycles, bill_months, billing_volatility,
    calendar_window, payment_reliability, payment_timing,
)


def value(n):
    return Decimal(n)


def test_pri_example_uses_opening_once_and_does_not_cap():
    expected = calendar_window("2026-06", 6)
    months = {month: BillingMonth(value(2000 if i == 0 else 9999), value(2000), value(2000 if i < 5 else 3000))
              for i, month in enumerate(expected)}
    assert payment_reliability(months, expected).pri_percentage == value("92.86")
    months[expected[-1]] = BillingMonth(value(9999), value(2000), value(9000))
    assert payment_reliability(months, expected).pri_percentage > 100
    assert payment_reliability(months, expected).warnings


@pytest.mark.parametrize("invoice", [0, -10])
def test_nonpositive_denominators(invoice):
    expected = calendar_window("2026-06", 6)
    months = {month: BillingMonth(value(0), value(invoice), value(1)) for month in expected}
    assert payment_reliability(months, expected).reason == "nonpositive_obligations"
    assert billing_volatility(months, expected).reason == "nonpositive_average_invoice"


def test_cv_population_zero_constant_and_partial():
    expected = calendar_window("2026-06", 6)
    months = {month: BillingMonth(value(0), value(invoice), None)
              for month, invoice in zip(expected[:3], (1000, 2000, 3000), strict=True)}
    result = billing_volatility(months, expected)
    assert result.billing_volatility_percentage == value("40.82")
    assert result.population_standard_deviation == value("816.50")
    assert result.data_status == "partial"
    assert result.missing_months == list(expected[3:])
    assert payment_reliability(months, expected).pri_percentage is None
    assert billing_volatility({month: BillingMonth(value(0), value(1), value(1)) for month in expected},
                              expected).billing_volatility_percentage == 0


def test_true_zero_and_signed_adjustments_contribute():
    months = ("2026-01", "2026-02", "2026-03")
    records = {month: BillingMonth(value(0), value(invoice), value(1))
               for month, invoice in zip(months, (0, -1, 4), strict=True)}
    assert billing_volatility(records, months).eligible_billing_months == 3
    assert billing_volatility(records, months).warnings


def test_repeated_products_and_identical_independent_amounts():
    date = datetime(2026, 1, 1)
    fields = (None, value(5), value(10), value(50), value(8))
    rows = [(date, "p1", *fields), (date, "p2", *fields)]
    repeated, empty = account_months(rows, "account_month_repeated")
    products, _ = account_months(rows, "product_month")
    conflicting, ambiguous = account_months(rows + [(datetime(2026, 1, 2), "p1", *fields)], "account_month_repeated")
    assert not empty
    assert repeated["2026-01"].invoice == 10
    assert products["2026-01"].invoice == 20
    assert not conflicting and ambiguous == ["2026-01"]
    assert account_months(rows + [rows[0]], "product_month")[1] == ["2026-01"]


def test_bill_versions_are_deduplicated_and_missing_payments_stay_missing():
    posted = datetime(2025, 1, 1)
    row = (posted, "invoice", None, None, value(10), value(50), value(60), None, "bill", 10)
    older = (*row[:5], value(30), value(0), value(40), "bill", 2)
    cycles, ambiguous = bill_cycles([older, row, row])
    assert bill_months(cycles, ambiguous) == {
        "2025-01": BillingMonth(value(10), value(50), None, value(60)),
    }
    conflicting = (*row[:5], value(25), *row[6:])
    cycles, ambiguous = bill_cycles([row, conflicting])
    assert ambiguous == {"2025-01"}
    assert not bill_months(cycles, ambiguous)


def test_timing_windows_include_paid_bills_with_no_prior_debt():
    rows = []
    for year in (2024, 2025):
        for month in range(1, 13):
            posted = datetime(year, month, 1)
            due = datetime(year, month, 15)
            settled = datetime(year, month, 20 if year == 2024 else 13)
            rows.append((posted, "invoice", due, settled, value(0), value(50), value(0), value(50), "bill", 1))
    cycles, ambiguous = bill_cycles(rows)
    short_otpr, short_apd = payment_timing(cycles, calendar_window("2025-12", 12), ambiguous)
    long_otpr, long_apd = payment_timing(cycles, calendar_window("2025-12", 60), ambiguous)
    assert short_otpr.total_billed_cycles == 12
    assert short_otpr.otpr_percentage == value(100)
    assert short_apd.average_payment_delay_days == value(-2)
    assert long_otpr.total_billed_cycles == 24
    assert long_otpr.otpr_percentage == value(50)
    assert long_apd.average_payment_delay_days == value("1.50")
    assert long_apd.data_status == "partial"


def test_on_time_payment_ratio_uses_due_day_and_excludes_bills_without_an_amount_due():
    rows = []
    for month, invoice in enumerate((50, 50, 50, 50, 50, 50, 0, -10, None, 50), start=1):
        posted = datetime(2025, month, 1)
        due = datetime(2025, month, 15) if month != 10 else None
        settled = datetime(2025, month, 15, 19) if month != 6 else None
        rows.append((posted, "invoice", due, settled, value(0),
                     value(invoice) if invoice is not None else None, value(0), None, "bill", 1))
    cycles, ambiguous = bill_cycles(rows)
    otpr, _ = payment_timing(cycles, calendar_window("2025-10", 10), ambiguous)
    assert otpr.total_billed_cycles == 6
    assert otpr.on_time_bills == 5
    assert otpr.otpr_percentage == value("83.33")
