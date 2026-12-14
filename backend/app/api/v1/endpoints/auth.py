from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import Service, current_user
from app.schemas.auth import LoginRequest, LoginResponse, UserProfile
from app.schemas.responses import ErrorResponse

router = APIRouter(prefix="/auth", tags=["authentication"])
unauthorized = {401: {"model": ErrorResponse}}
unavailable = {503: {"model": ErrorResponse}}


@router.post("/login", responses={
    **unauthorized, **unavailable,
    413: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 429: {"model": ErrorResponse},
})
def login(body: LoginRequest, request: Request, service: Service) -> LoginResponse:
    client = request.client.host if request.client else "unknown"
    return service.login(body, client)


@router.get("/me", responses={**unauthorized, **unavailable})
def me(user: Annotated[UserProfile, Depends(current_user)]) -> UserProfile:
    return user
