# TelcoCrib

TelcoCrib is an analyst workspace for searching by billing account number. Financial Overview prioritizes recorded credit score and rank and compares 12-month and five-year billing indicators side by side. Historical Analysis shows interactive credit and billing charts with individual date filters from three months to five years. The frontend is React and Vite. The backend is FastAPI with DuckDB.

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

Obtain `telcocrib.duckdb` through the team's private download, then save it as `backend/local-data/telcocrib.duckdb`. The repository ignores DuckDB snapshots and their sidecar files. Keep `backend/.env` and the private download URL outside Git.

Follow the backend and frontend setup above to install dependencies and generate a signing key. Before starting FastAPI, set these values in `backend/.env` or in the backend terminal environment:

```dotenv
FINANCIAL_DATA_SOURCE=duckdb_local
FINANCIAL_DUCKDB_PATH=local-data/telcocrib.duckdb
FINANCIAL_LOOKUP_ACCESS=bank_entitlements
```

- **Local test login.** Generate the synthetic auth CSV using the quick start and keep `AUTH_DATA_SOURCE=local` and `LOCAL_AUTH_CSV_PATH=local-data/synthetic-auth.csv`. In `FINANCIAL_ENTITLEMENTS_JSON`, map the demo bank ID `001` to the approved masked billing account numbers your team provides. Skip the `FINANCIAL_DATA_SOURCE=synthetic` setting from the quick start.
- **S3 team login.** Set `AUTH_DATA_SOURCE=s3` and configure the team's AWS profile, authentication object, and bank entitlements in the private backend configuration. The backend reads billing and credit from the snapshot. The AWS profile is used for sign-in.

Start both services, sign in, and search by billing account using an approved masked identifier. The snapshot opens read-only. The dashboard reports billing and credit coverage separately, uses the latest identifiable version of each bill, and flags ambiguous months.

Expand **Calculation details** on an indicator card to see its supporting amounts or counts. Select **View history** and hover or tap a chart to see an exact value. Payment behaviour charts use the 12 months ending at each plotted month. Each chart's filter controls how many of those points are shown.

## Host the backend with a DuckDB snapshot

The hosted backend uses the same snapshot queries as local development. On AWS EC2, store the approved `telcocrib.duckdb` on a persistent EBS volume. Copy each approved release from private S3 to the server once. If FastAPI runs in Docker, mount the file read-only and use its path inside the container. [Amazon EBS volumes](https://docs.aws.amazon.com/ebs/latest/userguide/ebs-volumes.html)

Set these values in the backend's private runtime environment.

```dotenv
APP_ENV=production
APP_HOST=0.0.0.0
AUTH_DATA_SOURCE=s3
AWS_PROFILE=
ALLOW_LEGACY_S3_PASSWORDS=false
FINANCIAL_LOOKUP_ACCESS=bank_entitlements
FINANCIAL_DATA_SOURCE=duckdb_local
FINANCIAL_DUCKDB_PATH=/data/telcocrib.duckdb
```

- **Sign-in.** Supply a generated `JWT_SECRET_KEY`, the AWS region, and the private S3 authentication object settings from [backend/.env.example](backend/.env.example). Give the server's AWS workload role read access to that object. The production authentication CSV requires Argon2id password hashes.
- **Lookup permissions.** Configure approved bank-to-account mappings using `FINANCIAL_ENTITLEMENTS_JSON` or `FINANCIAL_ENTITLEMENTS_FILE`. For a file-based mapping in Docker, mount the file and use its container path.
- **Browser access.** Serve the frontend build over HTTPS and route `/api/v1` to the backend through the same origin. If frontend and backend use separate origins, configure `VITE_API_BASE_URL` before building the frontend and set `CORS_ALLOWED_ORIGINS` on the backend to the allowed HTTPS frontend origins.

For a Docker deployment with a reverse proxy on the same host, run this from the repository root. This example assumes the EBS volume is mounted at `/var/lib/telcocrib` and the backend's private environment file is at `/etc/telcocrib/backend.env`. Make the snapshot readable by the container user, UID `10001`.

```sh
docker build -t telcocrib-backend ./backend
docker run -d --name telcocrib-backend \
  --env-file /etc/telcocrib/backend.env \
  --mount type=bind,source=/var/lib/telcocrib/telcocrib.duckdb,target=/data/telcocrib.duckdb,readonly \
  -p 127.0.0.1:8000:8000 telcocrib-backend
```

Check `GET /api/v1/health` for liveness. Then sign in, check `GET /api/v1/data/availability` with the bearer token, and run a lookup for an approved account. Validate the reported billing and credit periods and measure lookup time on the host.

For an update, stage and validate the next version separately on the persistent volume. Keep the previous version for rollback. Stop the backend, switch the file, and start the backend again so it reads the new snapshot manifest. For the single-file Docker mount above, recreate the container so the mount picks up the replacement file.

## Work with direct S3 reads

Copy [backend/.env.example](backend/.env.example) to `backend/.env` and configure it for the approved environment. Set `AUTH_DATA_SOURCE=s3`, `FINANCIAL_DATA_SOURCE=s3_direct`, the bucket and object paths, and a generated JWT signing key. The backend needs read access to those S3 objects and the DuckDB `httpfs` and `aws` extensions. The backend Dockerfile installs both extensions. For a hosted instance, assign an AWS workload role and configure bank entitlements. See the [backend setup](backend/README.md#s3-synchronization-and-authorization).

Direct mode reads credit Parquet and billing Parquet or CSV from S3 without a disk-backed dataset cache. On-time payment ratio and average payment delay require bill-level records with timing fields. The first billing scan and individual raw-file lookups can take time. Keep credentials, private `.env` files, and datasets outside Git.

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
