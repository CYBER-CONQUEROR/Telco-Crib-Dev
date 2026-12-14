from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext

from app.schemas.financial_metrics import BillingVolatility, PaymentReliability

CENT = Decimal("0.01")


@dataclass(frozen=True)
class BillingMonth:
    opening: Decimal | None
    invoice: Decimal | None
    payments: Decimal | None
    outstanding: Decimal | None = None


def calendar_window(end: str, months: int) -> tuple[str, ...]:
    as_of = date.fromisoformat(end + "-01")
    index = (as_of.year - 1) * 12 + as_of.month - 1
    return tuple(f"{i // 12 + 1:04d}-{i % 12 + 1:02d}" for i in range(index - months + 1, index + 1))


def account_months(rows, grain: str):
    grouped = defaultdict(list)
    for posted_at, product, due_at, opening, invoice, debt, payment in rows:
        grouped[posted_at.strftime("%Y-%m")].append((product, posted_at, due_at, opening, invoice, debt, payment))
    values, ambiguous = {}, []
    for month, items in grouped.items():
        if grain == "account_month_repeated":
            # Equality at account/date AND full financial signature; never dedupe by amount alone.
            signatures = {row[1:] for row in items}
            if len(signatures) != 1:
                ambiguous.append(month)
                continue
            _, _, opening, invoice, outstanding, payment = signatures.pop()
        elif grain == "product_month":
            products = [row[0] for row in items]
            if None in products or len(set(products)) != len(products):
                ambiguous.append(month)
                continue
            opening, invoice, outstanding, payment = (
                sum((row[index] for row in items), Decimal(0))
                if all(row[index] is not None for row in items) else None
                for index in (3, 4, 5, 6)
            )
        else:
            ambiguous.append(month)
            continue
        values[month] = BillingMonth(opening, invoice, payment, outstanding)
    return values, sorted(ambiguous)


def displayed(value: Decimal | None) -> Decimal | None:
    return value.quantize(CENT) if value is not None else None


def payment_reliability(months: dict[str, BillingMonth], expected: tuple[str, ...]) -> PaymentReliability:
    if not expected:
        return PaymentReliability(data_status="unavailable", reason="billing_period_unavailable",
                                  period_start=None, period_end=None, expected_months=0,
                                  available_months=0, missing_months=[])
    eligible = [key for key in expected if key in months and
                months[key].invoice is not None and months[key].payments is not None]
    missing = [key for key in expected if key not in eligible]
    first = months.get(expected[0])
    opening = first.opening if first else None
    with localcontext() as context:
        context.prec = 60
        args = dict(period_start=expected[0], period_end=expected[-1], expected_months=len(expected),
                    available_months=len(eligible), missing_months=missing, opening_balance=displayed(opening))
        if missing or opening is None:
            return PaymentReliability(**args, data_status="unavailable",
                                      reason="opening_balance_missing" if opening is None else "incomplete_period",
                                      warnings=["A complete billing period with a verified opening balance is required."])
        invoices = sum(months[key].invoice for key in expected)
        payments = sum(months[key].payments for key in expected)
        obligations = opening + invoices
        args.update(total_net_invoices=displayed(invoices), total_recorded_payments=displayed(payments),
                    total_financial_obligations=displayed(obligations))
        if obligations <= 0:
            return PaymentReliability(**args, data_status="invalid_data", reason="nonpositive_obligations",
                                      warnings=["Opening balance plus net invoices must be positive."])
        percentage = payments / obligations * 100
        warnings = []
        if percentage > 100:
            warnings.append("Recorded payments exceed measured obligations.")
        if opening < 0 or any(months[key].invoice < 0 for key in expected):
            warnings.append("Includes signed credits or invoice adjustments.")
        return PaymentReliability(**args, pri_percentage=displayed(percentage), data_status="available",
                                  warnings=warnings)


def billing_volatility(months: dict[str, BillingMonth], expected: tuple[str, ...]) -> BillingVolatility:
    invoices = [months[key].invoice for key in expected if key in months and months[key].invoice is not None]
    missing = [key for key in expected if key not in months or months[key].invoice is None]
    args = dict(period_start=expected[0] if expected else None, period_end=expected[-1] if expected else None,
                expected_months=len(expected), eligible_billing_months=len(invoices), missing_months=missing)
    if len(invoices) < 2:
        return BillingVolatility(**args, data_status="unavailable", reason="fewer_than_two_invoice_months",
                                 warnings=["At least two verified invoice months are required."])
    with localcontext() as context:
        context.prec = 60
        mean = sum(invoices) / len(invoices)
        stddev = (sum((value - mean) ** 2 for value in invoices) / len(invoices)).sqrt()
        args.update(average_monthly_invoice=displayed(mean), population_standard_deviation=displayed(stddev))
        if mean <= 0:
            return BillingVolatility(**args, data_status="invalid_data", reason="nonpositive_average_invoice",
                                     warnings=["The average invoice must be positive."])
        warnings = ["Includes signed invoice adjustments."] if min(invoices) < 0 else []
        if missing:
            warnings.append("Calculated only over verified invoice months.")
        return BillingVolatility(**args, data_status="partial" if missing else "available",
                                 reason="incomplete_period" if missing else None,
                                 billing_volatility_percentage=displayed(stddev / mean * 100), warnings=warnings)
