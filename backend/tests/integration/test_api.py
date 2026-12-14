import secrets
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app
from app.services.s3_service import SourceSnapshot
from conftest import DEMO_PASSWORD, write_dataset

API = "/api/v1"


def login(client, email="analyst@example.test", password=DEMO_PASSWORD):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def bearer(token: str):
    return {"Authorization": f"Bearer {token}"}


def test_valid_login_normalization_and_bearer_profile(client):
    response = login(client, "  ANALYST@Example.Test ")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    result = response.json()
    assert result["success"] is True
    assert result["message"] == "Login successful"
    assert result["token_type"] == "bearer"
    assert result["expires_in"] == 900
    assert result["user"] == {
        "bank_id": "001", "bank_name": "Example Bank", "email": "analyst@example.test", "status": "active",
    }
    profile = client.get(f"{API}/auth/me", headers=bearer(result["access_token"]))
    assert profile.status_code == 200
    assert profile.json() == result["user"]


@pytest.mark.parametrize(("email", "password"), [
    ("analyst@example.test", "wrong-password"),
    ("unknown@example.test", DEMO_PASSWORD),
    ("inactive@example.test", DEMO_PASSWORD),
])
def test_all_bad_credentials_are_generic(client, email, password):
    response = login(client, email, password)
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid credentials."}


@pytest.mark.parametrize("payload", [
    {"email": "bad-email", "password": "do-not-return"},
    {"email": "analyst@example.test", "password": 1234},
    {"email": "analyst@example.test", "password": ""},
    {"email": "analyst@example.test"},
    {"email": "analyst@example.test", "password": "valid-string", "client_secret": "do-not-return"},
])
def test_invalid_request_does_not_echo_input(client, payload):
    result = client.post(f"{API}/auth/login", json=payload)
    assert result.status_code == 422
    assert result.json() == {"detail": "Invalid request body."}


@pytest.mark.parametrize("kind", ["expired", "invalid_signature", "invalid_algorithm", "invalid_audience", "malformed"])
def test_invalid_tokens(client, kind, settings):
    tokens = client.app.state.auth.tokens
    now = datetime.now(UTC)
    claims = {
        "sub": "001", "iss": settings.jwt_issuer, "aud": settings.jwt_audience,
        "iat": now - timedelta(minutes=16),
        "exp": now + timedelta(minutes=1),
    }
    if kind == "expired":
        claims["exp"] = now - timedelta(seconds=1)
    if kind == "invalid_audience":
        claims["aud"] = "other"
    key = secrets.token_bytes(64) if kind == "invalid_signature" else tokens.key
    algorithm = "HS512" if kind == "invalid_algorithm" else "HS256"
    token = "invalid" if kind == "malformed" else jwt.encode(claims, key, algorithm=algorithm)
    assert client.get(f"{API}/auth/me", headers=bearer(token)).status_code == 401


def test_me_rejects_missing_auth_header(client):
    assert client.get(f"{API}/auth/me").status_code == 401


@pytest.mark.parametrize("removed", [True, False])
def test_account_deactivation_or_removal_after_token(client, settings, rows, removed):
    token = login(client).json()["access_token"]
    updated = [rows[1]] if removed else [(*rows[0][:4], "inactive", "")]
    write_dataset(settings.local_auth_csv_path, updated)
    client.app.state.auth.cache.refresh()
    assert client.get(f"{API}/auth/me", headers=bearer(token)).status_code == 401


def test_account_rate_limit_uses_normalized_identifier(client):
    client.app.state.auth.limiter.clock = lambda: 10
    for _ in range(8):
        assert login(client, password="incorrect").status_code == 401
    response = login(client, " ANALYST@EXAMPLE.TEST ")
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"


def test_client_rate_limit_counts_different_accounts(client):
    client.app.state.auth.limiter.clock = lambda: 10
    for index in range(30):
        assert login(client, f"analyst{index}@example.test").status_code == 401
    assert login(client, "another@example.test").status_code == 429


@pytest.mark.parametrize("chunked", [False, True])
def test_request_size_limit(client, chunked):
    payload = iter([b"x" * 3000, b"x" * 1200]) if chunked else b"x" * 4200
    result = client.post(f"{API}/auth/login", content=payload, headers={"Content-Type": "application/json"})
    assert result.status_code == 413


def test_live_ready_docs_and_cors(client):
    assert client.get(f"{API}/health").json() == {"status": "ok"}
    assert client.get(f"{API}/ready").json() == {"status": "ready"}
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").json()["paths"][f"{API}/auth/me"]["get"]["security"]
    response = client.options(f"{API}/auth/me", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    })
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"


def test_ready_is_unavailable_until_a_valid_snapshot_loads(settings):
    settings.local_auth_csv_path.write_text("broken")
    with TestClient(create_app(settings)) as client:
        assert client.get(f"{API}/health").status_code == 200
        result = client.get(f"{API}/ready")
        assert result.status_code == 503
        assert result.json() == {"status": "not_ready"}
        assert login(client).status_code == 503


@pytest.mark.parametrize("enabled", [False, True])
def test_legacy_s3_passwords_require_explicit_development_opt_in(settings, rows, enabled):
    plain_row = (*rows[0][:3], DEMO_PASSWORD, *rows[0][4:])
    write_dataset(settings.local_auth_csv_path, [plain_row])
    content = settings.local_auth_csv_path.read_bytes()

    class StubS3Source:
        def fetch(self, _revision):
            return SourceSnapshot("synthetic-revision", content)

    s3_settings = Settings(
        _env_file=None,
        **(settings.model_dump() | {
            "app_env": "development",
            "auth_data_source": "s3",
            "allow_legacy_s3_passwords": enabled,
        }),
    )
    with TestClient(create_app(s3_settings, source=StubS3Source())) as client:
        assert client.get(f"{API}/ready").status_code == (200 if enabled else 503)
        assert login(client).status_code == (200 if enabled else 503)
        if enabled:
            persisted = client.app.state.auth.cache.path.read_bytes()
            assert DEMO_PASSWORD.encode() not in persisted
            assert b"$argon2id$" in persisted


@pytest.mark.parametrize(("environment", "source", "host"), [
    ("production", "s3", "127.0.0.1"),
    ("development", "local", "127.0.0.1"),
    ("development", "s3", "0.0.0.0"),
])
def test_legacy_s3_passwords_rejected_outside_loopback_s3_development(settings, environment, source, host):
    with pytest.raises(ValidationError, match="Legacy S3 passwords require loopback-only development mode"):
        Settings(
            _env_file=None,
            **(settings.model_dump() | {
                "app_env": environment,
                "auth_data_source": source,
                "app_host": host,
                "allow_legacy_s3_passwords": True,
            }),
        )
