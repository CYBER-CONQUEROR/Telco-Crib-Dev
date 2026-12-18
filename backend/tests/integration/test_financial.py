from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.dataset_sync_service import DatasetSync
from app.services.financial_source import SyntheticFinancialSource
from conftest import DEMO_PASSWORD
from scripts.make_synthetic_financial import BILLING, CREDIT, credit_file, generate


@pytest.fixture
def financial_settings(settings, tmp_path):
    directory = tmp_path / "synthetic"
    generate(directory)
    return Settings(_env_file=None, **(settings.model_dump() | {
        "financial_data_source": "synthetic", "financial_synthetic_dir": directory,
        "financial_cache_dir": tmp_path / "financial",
    }))


@pytest.fixture
def financial_api(financial_settings):
    with TestClient(create_app(financial_settings)) as client:
        result = client.post("/api/v1/auth/login", json={
            "email": "analyst@example.test", "password": DEMO_PASSWORD,
        })
        assert result.status_code == 200
        headers = {"Authorization": "Bearer " + result.json()["access_token"]}
        start = monotonic()
        while True:
            availability = client.get("/api/v1/data/availability", headers=headers).json()
            if availability["billing"]["data_status"] == availability["credit_ba"]["data_status"] == "available":
                break
            assert monotonic() - start < 8, availability
            sleep(0.02)
        yield client, headers


def _overview(client, headers, **kwargs):
    return client.post("/api/v1/customers/overview", json={"account_number": "000123"} | kwargs, headers=headers)


def test_overview_preserves_ids_and_produces_requested_examples(financial_api):
    client, headers = financial_api
    response = _overview(client, headers)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["customer"] == {"account_number": "000123", "cr_number": "CR-001"}
    score = result["primary_metrics"]["credit_score"]
    assert score["value"] == 48.125
    assert score["as_of_month"] == "2026-06"
    assert result["primary_metrics"]["credit_rank"]["value"] == 2
    pri = result["secondary_metrics"]["payment_reliability_indicator"]
    assert pri["pri_percentage"] == 92.86
    assert pri["opening_balance"] == 2000
    assert pri["total_net_invoices"] == 12000
    assert result["secondary_metrics"]["billing_volatility"]["billing_volatility_percentage"] == 40.82
    assert result["coverage"]["billing_as_of_month"] == "2026-06"
    assert _overview(client, headers, as_of_month="2026-02").json()["primary_metrics"]["credit_score"]["value"] == 0
    assert _overview(client, headers, as_of_month="2026-08").json()["primary_metrics"]["credit_score"]["value"] == 52
    assert _overview(client, headers, as_of_month="2025-12").json()["primary_metrics"]["credit_score"]["value"] is None


def test_exact_authorized_search_accepts_only_account_numbers(financial_api):
    client, headers = financial_api
    def search(kind, value):
        return client.post("/api/v1/customers/search", json={"identifier_type": kind, "identifier": value},
                           headers=headers)
    assert search("account_number", "123").status_code == 404
    assert search("account_number", "000123").status_code == 200
    for kind, identifier in (("cr_number", "CR-001"), ("product_serial_num", "0010")):
        assert search(kind, identifier).status_code == 422
        result = client.post("/api/v1/customers/overview", json={
            "identifier_type": kind, "identifier": identifier, "as_of_month": "2026-06"
        }, headers=headers)
        assert result.status_code == 422
    assert search("account_number", "999999").status_code == 404
    assert _overview(client, {}, as_of_month="2026-06").status_code == 401


def test_entitlement_file_limits_access_and_missing_years(financial_api, financial_settings, tmp_path):
    client, headers = financial_api
    policy = tmp_path / "policy.json"
    policy.write_text('{"001":["000124"]}', encoding="utf-8")
    financial_settings.financial_entitlements_file = policy
    assert _overview(client, headers).status_code == 404
    assert _overview(client, headers, account_number="000124").status_code == 200
    status = client.get("/api/v1/data/availability", headers=headers).json()
    assert status["billing"]["periods"] == ["2024-12", *[f"2026-{month:02d}" for month in range(1, 7)]]
    policy.write_text("{}", encoding="utf-8")
    assert _overview(client, headers).status_code == 403


def test_conflicting_credit_rows_do_not_block_billing(financial_api, financial_settings):
    client, headers = financial_api
    file = financial_settings.financial_synthetic_dir / CREDIT / "CCW_BA_JULY_2026_masked.parquet"
    credit_file(file, [("CR-001", "000123", 22, 1), ("CR-001", "000123", 25, 2)])
    client.app.state.customers.sync.refresh("BA")
    result = _overview(client, headers, as_of_month="2026-07").json()
    assert result["primary_metrics"]["credit_score"]["reason"] == "conflicting_credit_records"
    assert result["primary_metrics"]["credit_rank"]["value"] is None
    assert result["secondary_metrics"]["billing_volatility"]["data_status"] == "partial"


def test_failed_refresh_preserves_snapshot_then_expires(financial_settings):
    financial = financial_settings
    source = SyntheticFinancialSource(financial.financial_synthetic_dir)
    now = 0
    sync = DatasetSync(financial, source, clock=lambda: now)
    sync.refresh("billing")
    snapshots, _ = sync.view()
    previous = snapshots["billing"]
    file = financial.financial_synthetic_dir / BILLING / "DIM_BILL_2026_masked.csv"
    file.write_text("bad_column\ninvalid\n")
    sync.refresh("billing")
    snapshots, errors = sync.view()
    assert snapshots["billing"] is previous
    assert errors["billing"]
    now = financial.financial_cache_max_staleness_seconds
    assert sync.freshness(previous) == "stale"


def test_concurrent_lookups_use_separate_connections(financial_api):
    client, headers = financial_api
    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(lambda _: _overview(client, headers).status_code, range(4)))
    assert statuses == [200] * 4


def test_history_uses_exact_credit_snapshots_and_verified_billing(financial_api):
    client, headers = financial_api
    response = _overview(client, headers, include_history=True, as_of_month="2026-06")
    assert response.status_code == 200, response.text
    history = response.json()["history"]
    assert [row["month"] for row in history] == [f"2026-{month:02d}" for month in range(1, 7)]
    assert history[0]["credit"]["credit_score"]["value"] == 0
    assert history[1]["credit"] is None
    assert history[-1]["credit"]["credit_rank"]["value"] == 2
    assert history[-1]["invoice"] == 3000
    assert history[-1]["payments"] == 3000
    assert history[-1]["outstanding_balance"] == 9000
    indicators = history[-1]["billing_indicators"]
    assert indicators["payment_reliability"] == {"value": None, "data_status": "unavailable"}
    assert indicators["billing_volatility"] == {"value": 40.82, "data_status": "partial"}
    assert indicators["on_time_payment_ratio"]["value"] is None


def test_five_year_history_keeps_billing_months_when_credit_is_newer(financial_api):
    client, headers = financial_api
    response = _overview(client, headers, include_history=True, period_months=60)
    assert response.status_code == 200, response.text
    history = response.json()["history"]
    assert history[0]["month"] == "2021-07"
    assert history[-1]["month"] == "2026-08"
    assert history[-1]["credit"]["credit_score"]["value"] == 52
    assert history[-1]["billing_indicators"] is None
