import argparse
import json
import secrets
import statistics
import tempfile
from pathlib import Path
from time import perf_counter, sleep

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import PASSWORD_HASHER
from app.main import create_app
from scripts.hash_auth_csv import write_new_csv
from scripts.make_synthetic_financial import generate


def benchmark(iterations: int):
    with tempfile.TemporaryDirectory(prefix="telcocrib-synthetic-benchmark-") as work:
        root = Path(work)
        source = root / "financial-source"
        generate(source)
        account_source = root / "synthetic-auth.csv"
        password = secrets.token_urlsafe(16)
        write_new_csv(account_source, [{
            "bank_id": "001", "bank_name": "Synthetic Bank", "email": "benchmark@example.test",
            "password": PASSWORD_HASHER.hash(password), "status": "active", "client_secret": "",
        }])
        settings = Settings(_env_file=None, app_env="test", auth_data_source="local",
                            local_auth_csv_path=account_source, data_cache_dir=root / "auth-cache",
                            jwt_secret_key=secrets.token_urlsafe(32), financial_data_source="synthetic",
                            financial_synthetic_dir=source, financial_cache_dir=root / "financial-cache")
        start = perf_counter()
        with TestClient(create_app(settings)) as client:
            login = client.post("/api/v1/auth/login", json={"email": "benchmark@example.test", "password": password})
            login.raise_for_status()
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
            while True:
                availability = client.get("/api/v1/data/availability", headers=headers).json()
                if availability["billing"]["data_status"] == availability["credit_ba"]["data_status"] == "available":
                    break
                if perf_counter() - start > 30:
                    raise RuntimeError("Synthetic datasets did not become ready.")
                sleep(0.01)
            cold = perf_counter() - start
            samples = []
            # Each development instance has an intentional per-bank lookup limit.
            customer_service = client.app.state.customers
            tick = 0
            customer_service.limiter.clock = lambda: tick
            for _ in range(iterations):
                tick += 60
                before = perf_counter()
                response = client.post("/api/v1/customers/overview", headers=headers,
                                       json={"account_number": "000123"})
                response.raise_for_status()
                samples.append((perf_counter() - before) * 1000)
        return {"dataset": "synthetic", "iterations": iterations, "cold_to_billing_and_ba_ready_ms": round(cold * 1000, 2),
                "warm_p50_ms": round(statistics.median(samples), 2),
                "warm_p95_ms": round(statistics.quantiles(samples, n=20, method="inclusive")[18], 2)}


def main():
    parser = argparse.ArgumentParser(description="Measure cold and warm synthetic financial API latency.")
    parser.add_argument("--iterations", type=int, default=30)
    args = parser.parse_args()
    if args.iterations < 2:
        parser.error("Use at least two iterations.")
    print(json.dumps(benchmark(args.iterations), indent=2))


if __name__ == "__main__":
    main()
