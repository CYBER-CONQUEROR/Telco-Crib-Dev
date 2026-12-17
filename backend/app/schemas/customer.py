from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.data_availability import DatasetStatus
from app.schemas.financial_metrics import JsonDecimal, PrimaryMetrics, SecondaryMetrics

IdentifierType = Literal["account_number", "cr_number", "product_serial_num"]
Identifier = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f]+$"
)]
Month = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    identifier_type: IdentifierType
    identifier: Identifier


class OverviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    identifier_type: IdentifierType = "account_number"
    identifier: Identifier | None = None
    account_number: Identifier | None = None
    period_months: Literal[6, 12] | None = None
    as_of_month: Month | None = None
    include_history: bool = False
    section: Literal["full", "credit", "billing"] = "full"

    @model_validator(mode="after")
    def check_identifier(self):
        if (self.identifier is None) == (self.account_number is None):
            raise ValueError("Supply exactly one identifier.")
        if self.account_number and self.identifier_type != "account_number":
            raise ValueError("The account_number field requires the account_number identifier type.")
        if self.as_of_month and self.as_of_month < "0002-01":
            raise ValueError("The requested month is outside the supported calendar.")
        if self.section != "full" and self.include_history:
            raise ValueError("History requires the full overview.")
        if self.section == "billing" and self.account_number is None:
            raise ValueError("Billing indicators require an exact account number.")
        return self


class AccountChoice(BaseModel):
    account_number: str
    cr_number: str | None = None


class SearchResponse(BaseModel):
    accounts: list[AccountChoice]


class Coverage(BaseModel):
    requested_period_months: int
    requested_as_of_month: str | None
    billing_as_of_month: str | None
    credit_snapshot_month: str | None
    available_billing_months: list[str]
    missing_billing_months: list[str]
    billing_cache: DatasetStatus
    credit_cache: DatasetStatus
    warnings: list[str]


class HistoricalMonth(BaseModel):
    month: Month
    credit: PrimaryMetrics | None = None
    invoice: JsonDecimal | None = None
    payments: JsonDecimal | None = None
    opening_balance: JsonDecimal | None = None
    outstanding_balance: JsonDecimal | None = None


class CustomerOverview(BaseModel):
    customer: AccountChoice
    primary_metrics: PrimaryMetrics
    secondary_metrics: SecondaryMetrics
    insights: dict[str, SecondaryMetrics] = Field(default_factory=dict)
    coverage: Coverage
    history: list[HistoricalMonth] | None = None


class FinancialErrorResponse(BaseModel):
    code: str
    detail: str
    accounts: list[AccountChoice] = Field(default_factory=list)
