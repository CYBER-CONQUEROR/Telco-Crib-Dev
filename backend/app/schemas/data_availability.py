from pydantic import BaseModel, Field

from app.schemas.financial_metrics import DataStatus


class DatasetStatus(BaseModel):
    data_status: DataStatus
    snapshot_time: str | None = None
    periods: list[str] = Field(default_factory=list)
    last_refresh_error: str | None = None


class DataAvailability(BaseModel):
    ready: bool
    billing: DatasetStatus
    credit_ba: DatasetStatus
    credit_cr: DatasetStatus
    customer_insights: DatasetStatus
    billing_grain: str
    billing_account_link_verified: bool
    cr_lookup_verified: bool
    product_lookup_verified: bool
