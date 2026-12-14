import csv
import secrets
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import PASSWORD_HASHER
from app.main import create_app
from app.utils.credentials import SOURCE_COLUMNS

DEMO_PASSWORD = "Synthetic-login-only-!342"


@pytest.fixture(scope="session")
def synthetic_hash():
    return PASSWORD_HASHER.hash(DEMO_PASSWORD)


@pytest.fixture
def rows(synthetic_hash):
    return [
        ("001", "Example Bank", "Analyst@Example.test", synthetic_hash, "active", "ignored-marker"),
        ("002", "Other Bank", "inactive@example.test", synthetic_hash, "inactive", ""),
    ]


def write_dataset(path: Path, records, columns=SOURCE_COLUMNS):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(records)


@pytest.fixture
def settings(tmp_path, rows):
    path = tmp_path / "synthetic-auth.csv"
    write_dataset(path, rows)
    return Settings(
        _env_file=None, app_env="test", auth_data_source="local", local_auth_csv_path=path,
        data_cache_dir=tmp_path / "cache", jwt_secret_key=secrets.token_urlsafe(32),
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as test_client:
        yield test_client
