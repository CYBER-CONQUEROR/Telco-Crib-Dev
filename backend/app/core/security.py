import base64
import binascii
import re
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher, extract_parameters
from argon2.exceptions import VerificationError
from argon2.low_level import Type

from app.core.config import Settings
from app.core.exceptions import InvalidCredentials

PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1, type=Type.ID)
_PHC = re.compile(r"\$argon2id\$v=19\$m=[0-9]+,t=[0-9]+,p=[0-9]+\$([A-Za-z0-9+/]+)\$([A-Za-z0-9+/]+)")


def supported_hash(value: str) -> bool:
    if len(value) > 256 or not (match := _PHC.fullmatch(value)):
        return False
    try:
        params = extract_parameters(value)
        salt, digest = (
            base64.b64decode(part + "=" * (-len(part) % 4), validate=True)
            for part in match.groups()
        )
    except (ValueError, binascii.Error):
        return False
    return (
        19456 <= params.memory_cost <= 131072
        and 2 <= params.time_cost <= 5
        and 1 <= params.parallelism <= 4
        and 16 <= len(salt) <= 64
        and 16 <= len(digest) <= 64
    )


class TokenService:
    def __init__(self, settings: Settings):
        encoded = settings.jwt_secret_key.get_secret_value()
        self.key = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        self.algorithm = settings.jwt_algorithm
        self.issuer = settings.jwt_issuer
        self.audience = settings.jwt_audience
        self.lifetime = timedelta(minutes=settings.jwt_access_token_expire_minutes)

    def issue(self, bank_id: str) -> str:
        now = datetime.now(UTC)
        return jwt.encode(
            {"sub": bank_id, "iat": now, "exp": now + self.lifetime,
             "iss": self.issuer, "aud": self.audience},
            self.key, algorithm=self.algorithm,
        )

    def subject(self, token: str) -> str:
        if len(token) > 4096:
            raise InvalidCredentials
        try:
            claims = jwt.decode(
                token, self.key, algorithms=[self.algorithm],
                issuer=self.issuer, audience=self.audience,
                options={"require": ["sub", "iat", "exp", "iss", "aud"], "strict_aud": True},
            )
        except jwt.InvalidTokenError:
            raise InvalidCredentials from None
        if not claims["sub"] or len(claims["sub"]) > 128:
            raise InvalidCredentials
        return claims["sub"]


def dummy_hash() -> str:
    return PASSWORD_HASHER.hash(secrets.token_urlsafe(32))


def verify_password(encoded: str, candidate: str) -> bool:
    try:
        return PASSWORD_HASHER.verify(encoded, candidate)
    except VerificationError:
        return False
