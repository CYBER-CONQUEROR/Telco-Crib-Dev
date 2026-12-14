import json
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.dependencies import current_user
from app.schemas.auth import UserProfile
from app.schemas.customer import (
    CustomerOverview, FinancialErrorResponse, OverviewRequest, SearchRequest, SearchResponse,
)
from app.services.customer_service import CustomerService

router = APIRouter(prefix="/customers", tags=["customer intelligence"])
Authenticated = Annotated[UserProfile, Depends(current_user)]
errors = {status: {"model": FinancialErrorResponse} for status in (403, 404, 409, 422, 429, 503)}


def service(request: Request) -> CustomerService:
    return request.app.state.customers


FinancialService = Annotated[CustomerService, Depends(service)]


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def numeric_json(value) -> str:
    """Encode finite DuckDB decimals as JSON numbers with their precision intact."""
    if isinstance(value, Decimal):
        return format(value, "f") if value.is_finite() else "null"
    if isinstance(value, dict):
        return "{" + ",".join(json.dumps(key) + ":" + numeric_json(item) for key, item in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ",".join(map(numeric_json, value)) + "]"
    return json.dumps(value, allow_nan=False)


@router.post("/search", response_model=SearchResponse, responses=errors)
def search(body: SearchRequest, request: Request, user: Authenticated, financial: FinancialService):
    """Resolve exact identifiers within the authenticated bank's account entitlements."""
    return financial.search(user.bank_id, client_address(request), body)


@router.post("/overview", response_model=CustomerOverview, responses={
    **errors,
    200: {"content": {"application/json": {"example": {
        "customer": {"account_number": "000123", "cr_number": "CR-001"},
        "primary_metrics": {
            "credit_score": {"value": 48.125, "source": "Credit_Details/CCW_BA_JUNE_2026_masked.parquet",
                             "credit_scope": "account", "as_of_month": "2026-06", "data_status": "available"},
            "credit_rank": {"value": 2, "source": "Credit_Details/CCW_BA_JUNE_2026_masked.parquet",
                            "credit_scope": "account", "as_of_month": "2026-06", "data_status": "available"},
        },
        "secondary_metrics": {
            "payment_reliability_indicator": {
                "pri_percentage": 92.86, "opening_balance": 2000, "total_net_invoices": 12000,
                "total_recorded_payments": 13000, "total_financial_obligations": 14000,
                "period_start": "2026-01", "period_end": "2026-06", "expected_months": 6,
                "available_months": 6, "missing_months": [], "data_status": "available",
            },
            "billing_volatility": {
                "billing_volatility_percentage": 40.82, "average_monthly_invoice": 2000,
                "population_standard_deviation": 816.50, "period_start": "2026-01", "period_end": "2026-06",
                "expected_months": 6, "eligible_billing_months": 6, "missing_months": [], "data_status": "available",
            },
        },
        "coverage": {
            "requested_period_months": 6, "requested_as_of_month": None,
            "billing_as_of_month": "2026-06", "credit_snapshot_month": "2026-06",
            "available_billing_months": ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"],
            "missing_billing_months": [], "billing_cache": {"data_status": "available"},
            "credit_cache": {"data_status": "available"}, "warnings": [],
        },
    }}}},
})
def overview(body: OverviewRequest, request: Request, user: Authenticated, financial: FinancialService):
    """Return source credit score and rank first, followed by calculated billing metrics."""
    result = financial.overview(user.bank_id, client_address(request), body)
    return Response(numeric_json(result.model_dump()), media_type="application/json")
