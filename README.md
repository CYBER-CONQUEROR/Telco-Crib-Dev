# TelcoCrib

TelcoCrib is an analyst workspace for looking up recorded credit scores, credit ranks, and billing indicators. It includes a financial overview and six- or twelve-month historical views. The frontend is React and Vite. The backend is FastAPI with DuckDB.

| Directory | Contents |
| --- | --- |
| [Frontend](Frontend/) | Sign-in, account search, financial overview, historical charts, and Playwright tests |
| [backend](backend/) | Authentication, customer APIs, DuckDB queries, and pytest tests |

## Quick start with demo data

Use Python 3.12 and Node.js 22.13+ on the 22.x line, or Node.js 24+. The demo runs with generated fixtures and requires no AWS account.

### 1. Start FastAPI

From the repository root, run the commands for your shell. The fixture generators expect new output paths. On later runs, skip them and reuse the existing fixtures.

**Windows PowerShell**

```powershell
cd backend
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt

New-Item -ItemType Directory -Force local-data | Out-Null
& $python -m scripts.make_synthetic_csv local-data/synthetic-auth.csv
& $python -m scripts.make_synthetic_financial local-data/synthetic-financial

$env:AUTH_DATA_SOURCE = "local"
$env:LOCAL_AUTH_CSV_PATH = "local-data/synthetic-auth.csv"
$env:FINANCIAL_DATA_SOURCE = "synthetic"
$env:JWT_SECRET_KEY = & $python -c "import secrets; print(secrets.token_urlsafe(32))"
& $python -m app.main
```

**macOS and Linux**

```sh
cd backend
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt

mkdir -p local-data
python -m scripts.make_synthetic_csv local-data/synthetic-auth.csv
python -m scripts.make_synthetic_financial local-data/synthetic-financial

export AUTH_DATA_SOURCE=local
export LOCAL_AUTH_CSV_PATH=local-data/synthetic-auth.csv
export FINANCIAL_DATA_SOURCE=synthetic
export JWT_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m app.main
```

### 2. Start Vite

In a second terminal from the repository root:

```sh
cd Frontend
npm ci
npm run dev
```

Open [TelcoCrib](http://localhost:5173/login), sign in as `analyst@example.test` with `TelcoCrib-demo-only-2026!`, then search for billing account `000123`. Vite proxies API requests to FastAPI on port 8000. The backend exposes [Swagger UI](http://127.0.0.1:8000/docs) and a [health endpoint](http://127.0.0.1:8000/api/v1/health).

## Test with a shared DuckDB snapshot

Obtain `telcocrib.duckdb` through the team's private download, then save it as `backend/local-data/telcocrib.duckdb`. Keep the snapshot and `backend/.env` outside Git.

Follow the backend and frontend setup above to install dependencies and generate a signing key. Before starting FastAPI, set these values in `backend/.env` or in the backend terminal environment:

```dotenv
FINANCIAL_DATA_SOURCE=duckdb_snapshot
DUCKDB_SNAPSHOT_PATH=local-data/telcocrib.duckdb
FINANCIAL_LOOKUP_ACCESS=bank_entitlements
```

- **Local test login.** Generate the synthetic auth CSV using the quick start and keep `AUTH_DATA_SOURCE=local` and `LOCAL_AUTH_CSV_PATH=local-data/synthetic-auth.csv`. In `FINANCIAL_ENTITLEMENTS_JSON`, map the demo bank ID `001` to the approved masked billing account numbers your team provides. Skip the `FINANCIAL_DATA_SOURCE=synthetic` setting from the quick start.
- **S3 team login.** Set `AUTH_DATA_SOURCE=s3` and configure the team's AWS profile, authentication object, and bank entitlements in the private backend configuration. The backend reads billing and credit from the snapshot. The AWS profile is used for sign-in.

Start both services, sign in, and search by billing account using an approved masked identifier. The snapshot opens read-only. The dashboard reports billing and credit coverage separately, and it flags months with multiple bill rows for review before calculating billing indicators. Product serial search needs a source with product serials.

## Work with S3

Copy [backend/.env.example](backend/.env.example) to `backend/.env` and configure it for the approved environment. Set `AUTH_DATA_SOURCE=s3`, `FINANCIAL_DATA_SOURCE=s3_direct`, the bucket and object paths, and a generated JWT signing key. The backend needs read access to those S3 objects and the DuckDB `httpfs` and `aws` extensions. The backend Dockerfile installs both extensions. For a hosted instance, assign an AWS workload role and configure bank entitlements. See the [backend setup](backend/README.md#s3-synchronization-and-authorization).

Direct mode reads credit Parquet and billing CSVs from S3 without a disk-backed dataset cache. The first billing scan and individual raw-file lookups can take time. The overview loads credit score and rank separately from billing indicators. Keep credentials, private `.env` files, and datasets outside Git.

## Run checks

From `backend/`, using the virtual environment:

```sh
python -m pytest
```

From `Frontend/`:

```sh
npm run lint
npm run format:check
npm run build
npx playwright install chromium
npm test
```

See the [frontend guide](Frontend/README.md) for the API proxy and deployment settings, the [backend guide](backend/README.md) for API examples, and the [data dictionary](backend/DATA_DICTIONARY.md) for metric definitions.
