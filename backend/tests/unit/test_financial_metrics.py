from datetime import datetime
from decimal import Decimal

import pytest

from app.services.analytics_service import BillingMonth, account_months, billing_volatility, calendar_window, payment_reliability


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
