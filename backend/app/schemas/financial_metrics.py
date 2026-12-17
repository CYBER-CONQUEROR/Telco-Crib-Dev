from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, WithJsonSchema

DataStatus = Literal["available", "partial", "unavailable", "stale", "invalid_data"]
JsonDecimal = Annotated[Decimal, WithJsonSchema({"type": "number"})]
Number = JsonDecimal | int | float


class Metric(BaseModel):
    data_status: DataStatus
    reason: str | None = None
    warnings: list[str] = Field(default_factory=list)


class CreditValue(Metric):
    value: Number | str | None = None
    source: str | None = None
    credit_scope: Literal["account"] = "account"
    as_of_month: str | None = None


class CreditScore(CreditValue):
    value: Number | None = None


class PrimaryMetrics(BaseModel):
    credit_score: CreditScore
    credit_rank: CreditValue


class PeriodMetric(Metric):
    period_start: str | None
    period_end: str | None
    expected_months: int
    missing_months: list[str]


class PaymentReliability(PeriodMetric):
    pri_percentage: JsonDecimal | None = None
    opening_balance: JsonDecimal | None = None
    total_net_invoices: JsonDecimal | None = None
    total_recorded_payments: JsonDecimal | None = None
    total_financial_obligations: JsonDecimal | None = None
    available_months: int


class BillingVolatility(PeriodMetric):
    billing_volatility_percentage: JsonDecimal | None = None
    average_monthly_invoice: JsonDecimal | None = None
    population_standard_deviation: JsonDecimal | None = None
    eligible_billing_months: int


class OnTimePaymentRatio(PeriodMetric):
    otpr_percentage: JsonDecimal | None = None
    on_time_bills: int = 0
    total_billed_cycles: int = 0


class AveragePaymentDelay(PeriodMetric):
    average_payment_delay_days: JsonDecimal | None = None
    total_settled_bills: int = 0


class SecondaryMetrics(BaseModel):
    payment_reliability_indicator: PaymentReliability
    billing_volatility: BillingVolatility
    on_time_payment_ratio: OnTimePaymentRatio | None = None
    average_payment_delay: AveragePaymentDelay | None = None
