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

    for row in rows:
        if len(row) == 10:
            posted_at, invoice_no, due_at, settled_at, opening, invoice, debt, payment, bill_seq, bill_version = row
            product = invoice_no
        elif len(row) == 7:
            posted_at, product, due_at, opening, invoice, debt, payment = row
        else:
            raise ValueError(f"Unexpected billing row column count: {len(row)}")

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

        elif grain == "bill_cycle":
            if len(items) != 1:
                ambiguous.append(month)
                continue

            _, _, _, opening, invoice, outstanding, payment = items[0]

            #opening, invoice, outstanding, payment = (
                #sum((row[index] for row in items), Decimal(0))
                #if all(row[index] is not None for row in items) else None
               # for index in (3, 4, 5, 6)
           # )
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


def bill_level_metrics(rows, expected):
    """Calculate monthly financial metrics and bill-cycle OTPR/APD from bill-level Parquet rows."""
    from collections import defaultdict
    from app.schemas.financial_metrics import AveragePaymentDelay, OnTimePaymentRatio

    grouped = defaultdict(list)
    for row in rows:
        if len(row) != 10:
            continue
        bill_dtm, invoice_no, due, settled, opening, invoice, outstanding, payments, seq, version = row
        if bill_dtm is None:
            continue
        grouped[(str(seq), str(invoice_no), bill_dtm)].append((due, settled, opening, invoice, outstanding, payments))

    cycles = []
    for key, parts in grouped.items():
        due_values = {p[0] for p in parts if p[0] is not None}
        settled_values = {p[1] for p in parts if p[1] is not None}
        due = next(iter(due_values)) if len(due_values) == 1 else None
        settled = next(iter(settled_values)) if len(settled_values) == 1 else None
        def total(index):
            vals = [p[index] for p in parts if p[index] is not None]
            return sum(vals, Decimal(0)) if vals else None
        opening = next((p[2] for p in parts if p[2] is not None), None)
        cycles.append({"date": key[2], "due": due, "settled": settled, "opening": opening,
                       "invoice": total(3), "outstanding": total(4), "payments": total(5),
                       "ambiguous": len(due_values) > 1 or len(settled_values) > 1})
    cycles.sort(key=lambda c: c["date"])

    grouped_months = defaultdict(list)
    for cycle in cycles:
        grouped_months[cycle["date"].strftime("%Y-%m")].append(cycle)
    months = {}
    for month, values in grouped_months.items():
        valid = [v for v in values if not v["ambiguous"]]
        if valid:
            months[month] = BillingMonth(
                opening=valid[0]["opening"],
                invoice=sum((v["invoice"] or Decimal(0) for v in valid), Decimal(0)),
                payments=sum((v["payments"] or Decimal(0) for v in valid), Decimal(0)),
                outstanding=valid[-1]["outstanding"],
            )

    eligible = []
    for index, cycle in enumerate(cycles):
        if cycle["date"].strftime("%Y-%m") not in expected or cycle["ambiguous"] or cycle["due"] is None:
            continue
        previous_debt = cycles[index - 1]["outstanding"] if index else None
        if previous_debt is not None and previous_debt > 0:
            eligible.append(cycle)
    on_time = sum(1 for cycle in eligible if cycle["settled"] is not None and cycle["settled"] <= cycle["due"])
    period = dict(period_start=expected[0] if expected else None,
                  period_end=expected[-1] if expected else None,
                  expected_months=len(expected), missing_months=[])
    if len(eligible) < 6:
        otpr = OnTimePaymentRatio(**period, data_status="unavailable",
                                  reason="fewer_than_six_eligible_billing_cycles",
                                  on_time_bills=on_time, total_billed_cycles=len(eligible))
    else:
        otpr = OnTimePaymentRatio(**period, data_status="available",
                                  otpr_percentage=displayed(Decimal(on_time) / Decimal(len(eligible)) * 100),
                                  on_time_bills=on_time, total_billed_cycles=len(eligible))

    settled = [c for c in cycles if c["date"].strftime("%Y-%m") in expected and
               c["settled"] is not None and c["due"] is not None and not c["ambiguous"]]
    delays = [(c["settled"].date() - c["due"].date()).days for c in settled]
    if not delays:
        apd = AveragePaymentDelay(**period, data_status="unavailable", reason="no_settled_bills", total_settled_bills=0)
    else:
        apd = AveragePaymentDelay(**period, data_status="available",
                                  average_payment_delay_days=displayed(Decimal(sum(delays)) / Decimal(len(delays))),
                                  total_settled_bills=len(delays))
    return months, otpr, apd
