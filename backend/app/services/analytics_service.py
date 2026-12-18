from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, localcontext

from app.schemas.financial_metrics import AveragePaymentDelay, BillingVolatility, OnTimePaymentRatio, PaymentReliability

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
    return tuple(f"{i // 12 + 1:04d}-{i % 12 + 1:02d}" for i in range(max(0, index - months + 1), index + 1))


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


@dataclass(frozen=True)
class BillCycle:
    posted_at: datetime
    due_at: datetime | None
    settled_at: datetime | None
    amount: BillingMonth


def bill_cycles(rows):
    """Select the latest known bill version and flag conflicting cycles."""
    grouped = defaultdict(list)
    ambiguous = set()
    for posted, invoice_no, due, settled, opening, invoice, debt, payment, seq, version in rows:
        if posted is None:
            continue
        identity = seq if seq is not None and seq != "" else invoice_no
        if identity is None or identity == "":
            ambiguous.add(posted.strftime("%Y-%m"))
            continue
        key = (posted, seq is not None and seq != "", identity)
        grouped[key].append((version, BillCycle(posted, due, settled, BillingMonth(opening, invoice, payment, debt))))

    cycles = []
    for (posted, _, _), versions in sorted(grouped.items()):
        latest = max((version for version, _ in versions if version is not None), default=None)
        selected = {cycle for version, cycle in versions if version == latest or version is None}
        if len(selected) == 1:
            cycles.append(selected.pop())
        else:
            ambiguous.add(posted.strftime("%Y-%m"))
    return cycles, ambiguous


def bill_months(cycles, ambiguous):
    grouped = defaultdict(list)
    for cycle in cycles:
        grouped[cycle.posted_at.strftime("%Y-%m")].append(cycle)
    months = {}
    for month, bills in grouped.items():
        if month in ambiguous:
            continue
        first, last = bills[0].posted_at, bills[-1].posted_at
        opening = {bill.amount.opening for bill in bills if bill.posted_at == first}
        outstanding = {bill.amount.outstanding for bill in bills if bill.posted_at == last}
        invoices = [bill.amount.invoice for bill in bills]
        payments = [bill.amount.payments for bill in bills]
        months[month] = BillingMonth(
            opening=opening.pop() if len(opening) == 1 else None,
            invoice=sum(invoices, Decimal(0)) if all(value is not None for value in invoices) else None,
            payments=sum(payments, Decimal(0)) if all(value is not None for value in payments) else None,
            outstanding=outstanding.pop() if len(outstanding) == 1 else None,
        )
    return months


def payment_timing(cycles, expected, ambiguous):
    present = {cycle.posted_at.strftime("%Y-%m") for cycle in cycles} - ambiguous
    missing = [month for month in expected if month not in present]
    period = dict(period_start=expected[0] if expected else None, period_end=expected[-1] if expected else None,
                  expected_months=len(expected), missing_months=missing)
    eligible, delays = [], []
    for cycle in cycles:
        month = cycle.posted_at.strftime("%Y-%m")
        if month in ambiguous or month not in expected or cycle.due_at is None:
            continue
        if cycle.amount.invoice is not None and cycle.amount.invoice > 0:
            eligible.append(cycle)
        if cycle.settled_at is not None:
            delays.append((cycle.settled_at.date() - cycle.due_at.date()).days)

    on_time = sum(1 for bill in eligible
                  if bill.settled_at is not None and bill.settled_at.date() <= bill.due_at.date())
    status = "partial" if missing else "available"
    otpr = OnTimePaymentRatio(
        **period, data_status=status if len(eligible) >= 6 else "unavailable",
        reason=("fewer_than_six_eligible_billing_cycles" if len(eligible) < 6
                else "incomplete_period" if missing else None),
        otpr_percentage=displayed(Decimal(on_time) / len(eligible) * 100) if len(eligible) >= 6 else None,
        on_time_bills=on_time, total_billed_cycles=len(eligible),
    )
    apd = AveragePaymentDelay(
        **period, data_status=status if delays else "unavailable",
        reason="no_settled_bills" if not delays else "incomplete_period" if missing else None,
        average_payment_delay_days=displayed(Decimal(sum(delays)) / len(delays)) if delays else None,
        total_settled_bills=len(delays),
    )
    return otpr, apd
