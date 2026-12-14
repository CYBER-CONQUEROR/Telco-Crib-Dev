from contextlib import contextmanager

import duckdb
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import create_app
from app.repositories.customer_repository import CustomerRepository
from app.services.financial_lifecycle import create_financial_service
from app.services.financial_source import SyntheticFinancialSource

from conftest import DEMO_PASSWORD
from scripts.make_synthetic_financial import BILLING, billing_file, generate


@pytest.fixture
def direct_api(settings, tmp_path, monkeypatch):
    root = tmp_path / "remote-fixture"
    generate(root)
    billing_file(root / BILLING / "DIM_BILL_2025_masked.csv", [
        ("0123", "000125", "12/1/2025", "12/20/2025", 0, 1800, 0, 1800),
    ])
    settings.financial_data_source = "s3_direct"
    settings.financial_cache_dir = tmp_path / "financial"
    settings.financial_entitlements_json = {"001": ["000123", "000125", "000126"]}
    settings.financial_billing_account_link_verified = True
    settings.financial_cr_lookup_verified = True
    settings.financial_product_lookup_verified = True
    settings.financial_billing_grain = "account_month_repeated"
    service = create_financial_service(settings)

    @contextmanager
    def fixture_connection(_):
        with duckdb.connect() as db:
            yield db

    monkeypatch.setattr("app.services.direct_s3.direct_connection", fixture_connection)
    monkeypatch.setattr("app.services.customer_service.direct_connection", fixture_connection)
    monkeypatch.setattr(service.sync, "_uri", lambda key: str(root / key))
    service.sync.source = SyntheticFinancialSource(root)
    monkeypatch.setattr("app.main.create_financial_service", lambda _: service)
    for kind in ("billing", "BA"):
        service.sync.refresh(kind)
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/v1/auth/login", json={
            "email": "analyst@example.test", "password": DEMO_PASSWORD,
        })
        assert response.status_code == 200
        headers = {"Authorization": "Bearer " + response.json()["access_token"]}
        yield client, headers, service
    assert not settings.financial_cache_dir.exists()
    assert not settings.data_cache_dir.exists()


def test_direct_reads_csv_and_parquet_and_respects_entitlements(direct_api):
    client, headers, _ = direct_api
    response = client.post("/api/v1/customers/overview", headers=headers, json={"account_number": "000123"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["primary_metrics"]["credit_score"]["value"] == 48.125
    assert body["primary_metrics"]["credit_rank"]["value"] == 2
    assert body["secondary_metrics"]["payment_reliability_indicator"]["pri_percentage"] == 92.86
    assert body["secondary_metrics"]["billing_volatility"]["billing_volatility_percentage"] == 40.82

    for kind, identifier, expected in (
        ("account_number", "000125", 200),  # Present only in a billing CSV.
        ("account_number", "000126", 404),  # Entitled and absent.
        ("account_number", "999999", 404),  # Present in the source and outside the policy.
        ("product_serial_num", "0010", 200),
        ("cr_number", "CR-001", 200),
    ):
        response = client.post("/api/v1/customers/search", headers=headers,
                               json={"identifier_type": kind, "identifier": identifier})
        assert response.status_code == expected, response.text


def test_direct_does_not_report_missing_when_a_source_is_unavailable(direct_api, monkeypatch):
    client, headers, service = direct_api

    def unavailable(_):
        raise OSError

    monkeypatch.setattr(service.sync.source, "list", unavailable)
    service.sync.refresh("billing")
    assert service.availability().billing.data_status == "unavailable"
    response = client.post("/api/v1/customers/search", headers=headers,
                           json={"identifier_type": "account_number", "identifier": "000125"})
    assert response.status_code == 503, response.text


def test_authenticated_lookup_requires_login_but_no_bank_entitlements(direct_api):
    client, headers, service = direct_api
    service.settings.financial_entitlements_json = {}
    service.settings.financial_lookup_access = "authenticated"

    for kind, identifier in (
        ("account_number", "999999"),
        ("cr_number", "CR-001"),
        ("product_serial_num", "0010"),
    ):
        body = {"identifier_type": kind, "identifier": identifier}
        assert client.post("/api/v1/customers/search", json=body).status_code == 401
        response = client.post("/api/v1/customers/search", json=body, headers=headers)
        assert response.status_code == 200, response.text

    overview = client.post("/api/v1/customers/overview", json={"account_number": "999999"}, headers=headers)
    assert overview.status_code == 200
    assert overview.json()["customer"]["account_number"] == "999999"


def test_authenticated_lookup_is_limited_to_local_direct_s3(settings):
    for overrides in ({"app_host": "0.0.0.0"}, {"app_env": "production"}, {"financial_data_source": "s3"}):
        with pytest.raises(ValidationError, match="loopback-only direct-S3"):
            type(settings).model_validate(settings.model_dump() | {
                "financial_data_source": "s3_direct", "financial_lookup_access": "authenticated", **overrides,
            })


def test_overview_sections_query_only_the_requested_data(direct_api, monkeypatch):
    client, headers, _ = direct_api
    endpoint = "/api/v1/customers/overview"

    def unexpected_query(*args):
        pytest.fail("Queried the unrelated data source.")

    with monkeypatch.context() as patch:
        patch.setattr(CustomerRepository, "billing_rows", unexpected_query)
        credit = client.post(endpoint, headers=headers, json={"account_number": "000123", "section": "credit"})
    assert credit.status_code == 200, credit.text
    assert credit.json()["primary_metrics"]["credit_score"]["value"] == 52

    with monkeypatch.context() as patch:
        patch.setattr(CustomerRepository, "credit_record", unexpected_query)
        billing = client.post(endpoint, headers=headers, json={"account_number": "000123", "section": "billing"})
    assert billing.status_code == 200, billing.text
    assert billing.json()["secondary_metrics"]["payment_reliability_indicator"]["pri_percentage"] == 92.86
    forbidden = client.post(endpoint, headers=headers, json={"account_number": "999999", "section": "billing"})
    assert forbidden.status_code == 404
