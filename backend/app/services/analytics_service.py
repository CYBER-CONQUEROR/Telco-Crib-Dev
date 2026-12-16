
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext

from app.schemas.financial_metrics import (
    BillingVolatility,
    PaymentReliability,
    OnTimePaymentRatio,
    AveragePaymentDelay,
)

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

    return tuple(
        f"{i // 12 + 1:04d}-{i % 12 + 1:02d}"
        for i in range(index - months + 1, index + 1)
    )


def displayed(value: Decimal | None):
    return value.quantize(CENT) if value is not None else None


def account_months(rows, grain: str):
    grouped = defaultdict(list)

    for posted_at, product, due_at, opening, invoice, debt, payment in rows:
        grouped[posted_at.strftime("%Y-%m")].append(
            (product, posted_at, due_at, opening, invoice, debt, payment)
        )

    values, ambiguous = {}, []

    for month, items in grouped.items():
        if grain == "account_month_repeated":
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
                if all(row[index] is not None for row in items)
                else None
                for index in (3, 4, 5, 6)
            )
        else:
            ambiguous.append(month)
            continue

        values[month] = BillingMonth(
            opening, invoice, payment, outstanding
        )

    return values, sorted(ambiguous)


def payment_reliability(
    months: dict[str, BillingMonth],
    expected: tuple[str, ...],
) -> PaymentReliability:

    if not expected:
        return PaymentReliability(
            data_status="unavailable",
            reason="billing_period_unavailable",
            period_start=None,
            period_end=None,
            expected_months=0,
            available_months=0,
            missing_months=[],
        )

    eligible = [
        key for key in expected
        if key in months
        and months[key].invoice is not None
        and months[key].payments is not None
    ]

    missing = [key for key in expected if key not in eligible]
    first = months.get(expected[0])
    opening = first.opening if first else None

    args = dict(
        period_start=expected[0],
        period_end=expected[-1],
        expected_months=len(expected),
        available_months=len(eligible),
        missing_months=missing,
        opening_balance=displayed(opening),
    )

    if missing or opening is None:
        return PaymentReliability(
            **args,
            data_status="unavailable",
            reason=(
                "opening_balance_missing"
                if opening is None else "incomplete_period"
            ),
        )

    with localcontext() as context:
        context.prec = 60

        invoices = sum(
            (months[key].invoice for key in expected), Decimal(0)
        )
        payments = sum(
            (months[key].payments for key in expected), Decimal(0)
        )

        obligations = opening + invoices

        args.update(
            total_net_invoices=displayed(invoices),
            total_recorded_payments=displayed(payments),
            total_financial_obligations=displayed(obligations),
        )

        if obligations <= 0:
            return PaymentReliability(
                **args,
                data_status="invalid_data",
                reason="nonpositive_obligations",
            )

        pri = payments / obligations * 100

        warnings = []
        if pri > 100:
            warnings.append("Recorded payments exceed measured obligations.")

        return PaymentReliability(
            **args,
            pri_percentage=displayed(pri),
            data_status="available",
            warnings=warnings,
        )


def billing_volatility(
    months: dict[str, BillingMonth],
    expected: tuple[str, ...],
) -> BillingVolatility:

    invoices = [
        months[key].invoice
        for key in expected
        if key in months and months[key].invoice is not None
    ]

    missing = [
        key for key in expected
        if key not in months or months[key].invoice is None
    ]

    args = dict(
        period_start=expected[0] if expected else None,
        period_end=expected[-1] if expected else None,
        expected_months=len(expected),
        eligible_billing_months=len(invoices),
        missing_months=missing,
    )

    if len(invoices) < 2:
        return BillingVolatility(
            **args,
            data_status="unavailable",
            reason="fewer_than_two_invoice_months",
        )

    with localcontext() as context:
        context.prec = 60

        mean = sum(invoices) / len(invoices)

        stddev = (
            sum((value - mean) ** 2 for value in invoices)
            / len(invoices)
        ).sqrt()

        args.update(
            average_monthly_invoice=displayed(mean),
            population_standard_deviation=displayed(stddev),
        )

        if mean <= 0:
            return BillingVolatility(
                **args,
                data_status="invalid_data",
                reason="nonpositive_average_invoice",
            )

        return BillingVolatility(
            **args,
            billing_volatility_percentage=displayed(
                stddev / mean * 100
            ),
            data_status="partial" if missing else "available",
            reason="incomplete_period" if missing else None,
        )


def bill_level_metrics(rows, expected):
    """
    Expected row order:
    bill_dtm, invoice_no, payment_due_dtm, bill_settled_dtm,
    balance_fwd_amt, invoice_net_amt, outstanding_debt_amt,
    payments_amt, bill_seq, bill_version

    Do not silently select a bill version.
    Conflicting versions must be reviewed before calculating.
    """

    period_start = expected[0] if expected else None
    period_end = expected[-1] if expected else None

    base = dict(
        period_start=period_start,
        period_end=period_end,
        expected_months=len(expected),
        missing_months=[],
    )

    if not rows or not expected:
        return {}, OnTimePaymentRatio(
            **base,
            data_status="unavailable",
            reason="billing_records_unavailable",
        ), AveragePaymentDelay(
            **base,
            data_status="unavailable",
            reason="billing_records_unavailable",
        )

    grouped = defaultdict(list)

    for row in rows:
        (
            bill_date, invoice_no, due_date, settled_date,
            opening, invoice, outstanding, payment,
            bill_seq, bill_version,
        ) = row

        if bill_date is None:
            continue

        month = bill_date.strftime("%Y-%m")

        if month not in expected:
            continue

        key = (str(invoice_no), str(bill_seq))
        grouped[key].append(row)

    # Keep only invoices whose versions agree on their financial values.
    valid_bills = []
    ambiguous = False

    for key, versions in grouped.items():
        signatures = {
            (
                row[0], row[2], row[3], row[4],
                row[5], row[6], row[7]
            )
            for row in versions
        }

        if len(signatures) != 1:
            ambiguous = True
            continue

        valid_bills.append(versions[0])

    if ambiguous:
        otpr = OnTimePaymentRatio(
            **base,
            data_status="invalid_data",
            reason="conflicting_bill_versions",
            warnings=[
                "Conflicting bill versions detected. "
                "Bill-level results require version reconciliation."
            ],
        )

        apd = AveragePaymentDelay(
            **base,
            data_status="invalid_data",
            reason="conflicting_bill_versions",
        )

        return {}, otpr, apd

    # Monthly values for CV and PRI.
    monthly = defaultdict(list)

    for row in valid_bills:
        bill_date = row[0]
        month = bill_date.strftime("%Y-%m")
        monthly[month].append(row)

    monthly_values = {}

    for month, bills in monthly.items():
        opening_values = [r[4] for r in bills if r[4] is not None]
        invoice_values = [r[5] for r in bills if r[5] is not None]
        debt_values = [r[6] for r in bills if r[6] is not None]
        payment_values = [r[7] for r in bills if r[7] is not None]

        monthly_values[month] = BillingMonth(
            opening=opening_values[0] if opening_values else None,
            invoice=sum(invoice_values, Decimal(0))
            if invoice_values else None,
            payments=sum(payment_values, Decimal(0))
            if payment_values else None,
            outstanding=debt_values[-1] if debt_values else None,
        )

    # OTPR: previous outstanding debt > 0.
    eligible = [
        row for row in valid_bills
        if row[4] is not None
        and row[4] > 0
        and row[2] is not None
        and row[3] is not None
    ]

    if len(eligible) < 6:
        otpr = OnTimePaymentRatio(
            **base,
            data_status="unavailable",
            reason="fewer_than_six_eligible_bills",
            eligible_bills=len(eligible),
        )
    else:
        on_time = sum(
            1 for row in eligible if row[3].date() <= row[2].date()
        )

        otpr = OnTimePaymentRatio(
            **base,
            data_status="available",
            eligible_bills=len(eligible),
            on_time_bills=on_time,
            otpr_percentage=displayed(
                Decimal(on_time) / Decimal(len(eligible)) * 100
            ),
        )

    # APD: settled date minus due date.
    settled = [
        row for row in valid_bills
        if row[2] is not None and row[3] is not None
    ]

    if not settled:
        apd = AveragePaymentDelay(
            **base,
            data_status="unavailable",
            reason="no_settled_bills",
        )
    else:
        delays = [
            Decimal((row[3].date() - row[2].date()).days)
            for row in settled
        ]

        apd = AveragePaymentDelay(
            **base,
            data_status="available",
            settled_bills=len(delays),
            average_delay_days=displayed(
                sum(delays, Decimal(0)) / Decimal(len(delays))
            ),
        )

    return monthly_values, otpr, apd
