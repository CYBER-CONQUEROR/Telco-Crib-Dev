from threading import BoundedSemaphore

from app.core.exceptions import AuthenticationBusy, InvalidCredentials
from app.core.security import TokenService, dummy_hash, verify_password
from app.middleware.rate_limit import LoginRateLimiter
from app.schemas.auth import LoginRequest, LoginResponse, UserProfile
from app.services.cache_service import AuthCache


class AuthService:
    def __init__(self, cache: AuthCache, tokens: TokenService):
        self.cache = cache
        self.tokens = tokens
        self.limiter = LoginRateLimiter()
        self.hash_slots = BoundedSemaphore(4)
        self.fallback_hash = dummy_hash()

    def login(self, credentials: LoginRequest, client: str) -> LoginResponse:
        self.limiter.check(client, credentials.email)
        account = self.cache.by_email(credentials.email)
        if not self.hash_slots.acquire(blocking=False):
            raise AuthenticationBusy
        try:
            matches = verify_password(
                account.password_hash if account else self.fallback_hash,
                credentials.password.get_secret_value(),
            )
        finally:
            self.hash_slots.release()
        if not matches or account is None or account.profile.status != "active":
            raise InvalidCredentials
        # A refresh may have revoked or rotated this credential during verification.
        latest = self.cache.by_email(credentials.email)
        if latest != account:
            raise InvalidCredentials
        return LoginResponse(
            access_token=self.tokens.issue(account.profile.bank_id),
            expires_in=int(self.tokens.lifetime.total_seconds()),
            user=account.profile,
        )

    def profile(self, token: str) -> UserProfile:
        profile = self.cache.by_bank_id(self.tokens.subject(token))
        if not profile or profile.status != "active":
            raise InvalidCredentials
        return profile
