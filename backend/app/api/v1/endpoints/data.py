from fastapi import APIRouter

from app.api.v1.endpoints.customers import Authenticated, FinancialService
from app.schemas.data_availability import DataAvailability

router = APIRouter(prefix="/data", tags=["financial data availability"])


@router.get("/availability", response_model=DataAvailability)
def availability(_user: Authenticated, financial: FinancialService):
    """Report financial readiness separately from the existing authentication readiness endpoint."""
    return financial.availability()
