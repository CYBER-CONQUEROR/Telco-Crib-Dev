from fastapi import APIRouter

from app.api.v1.endpoints import auth, customers, data, health

router = APIRouter(prefix="/api/v1")
router.include_router(auth.router)
router.include_router(health.router)
router.include_router(customers.router)
router.include_router(data.router)
