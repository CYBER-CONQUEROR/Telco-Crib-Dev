from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.exceptions import InvalidCredentials
from app.schemas.auth import UserProfile
from app.services.auth_service import AuthService

bearer = HTTPBearer(auto_error=False)


def auth_service(request: Request) -> AuthService:
    return request.app.state.auth


Service = Annotated[AuthService, Depends(auth_service)]


def current_user(
    service: Service,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UserProfile:
    if not credentials:
        raise InvalidCredentials
    return service.profile(credentials.credentials)
