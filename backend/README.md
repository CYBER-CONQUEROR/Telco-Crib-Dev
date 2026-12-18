# TelcoCrib backend

## Phase 2 financial API

Phase 2 adds protected exact customer search, an account overview, and independent financial dataset readiness. See the [data dictionary](DATA_DICTIONARY.md) and [data quality report](DATA_QUALITY_REPORT.md) for verified synthetic cases and outstanding production validation.

| Method and path | Contract |
| --- | --- |
| `POST /api/v1/customers/search` | Sends an exact billing account number as the string `identifier`. The optional `identifier_type` accepts only `account_number`. Preserve leading zeros. |
| `POST /api/v1/customers/overview` | Sends `account_number`, optional `period_months` (6, 12, or 60), and optional `as_of_month` (`YYYY-MM`). Returns credit score and rank, plus `insights.1_year` and `insights.5_year`, each containing PRI, CV, OTPR, and APD with coverage. Set `include_history: true` on a full overview to receive monthly records. |
| `GET /api/v1/data/availability` | Returns authenticated, non-sensitive financial readiness, real detected billing months, the available BA/CR snapshot months, source freshness, and sanitized failure codes. |

Send the bearer token issued by Phase 1. Unauthorized and nonexistent accounts both return 404. Requests are rate-limited by client IP and bank. A request can return valid billing indicators when credit values are unavailable. Both insight windows end at the newest available billing month unless the request sets `as_of_month`.


### Run with the local DuckDB financial database

Place `telcocrib.duckdb` in `backend/local-data/`. Keep this large database out of Git. In `.env`, keep the existing authentication settings and set:

```dotenv
FINANCIAL_DATA_SOURCE=duckdb_local
FINANCIAL_LOOKUP_ACCESS=authenticated
FINANCIAL_DUCKDB_PATH=local-data/telcocrib.duckdb
```

The backend opens the prepared file read-only and queries `billing_records` and `credit_ba_snapshots` directly. The older `duckdb_snapshot` source name and `DUCKDB_SNAPSHOT_PATH` still work. `FINANCIAL_LOOKUP_ACCESS=authenticated` is for loopback testing. For a hosted deployment, use `FINANCIAL_LOOKUP_ACCESS=bank_entitlements` with a configured account policy.

Billing insights cover 12 and 60 months. The on-time payment ratio divides bills settled on or before their due date by all bills with a positive net invoice and a recorded due date. The ratio requires at least six eligible bills. Average payment delay uses settled bills with recorded due dates. Negative days represent early payment. The billing calculations use the latest identifiable version of each bill and report missing or ambiguous periods.

The dashboard requests `{"account_number":"000123","period_months":60,"include_history":true}` for Historical Analysis. The history includes monthly credit snapshots, net invoices, recorded payments, opening and outstanding balances, and rolling 12-month billing indicators. The 60-month request retains the full billing window when credit snapshots extend further. Missing observations stay null. Each rolling indicator includes its data status.

Start the API from the `backend` directory with `python -m app.main`. The local DuckDB file is not included in the application package or Git repository.

### Run with synthetic financial data

Follow the synthetic authentication setup below, then run these additional PowerShell commands before starting FastAPI:

```powershell
python -m scripts.make_synthetic_financial local-data/synthetic-financial
$env:FINANCIAL_DATA_SOURCE = 'synthetic'
python -m app.main
```

Sign in as the sample analyst at `/docs`, authorize with the token, and request `{"account_number":"000123","period_months":6}`. The synthetic June 2026 BA values are score `48.125` and rank `2`. PRI is `92.86` from `13000 / (2000 + 12000) × 100`. CV is `40.82` from the population standard deviation divided by the mean monthly invoice, multiplied by 100. PRI measures recorded payment coverage. CV measures relative invoice variability. Billing indicators include PRI, CV, OTPR, and APD when bill-level Parquet data is configured.

### S3 synchronization and authorization

Set `FINANCIAL_DATA_SOURCE=s3_direct` on the hosted backend to query live S3 data. The Docker image installs the DuckDB `httpfs` and `aws` extensions during the build. For a non-container install, install both extensions with the same DuckDB version that runs the API and point `DUCKDB_EXTENSION_DIRECTORY` at them. Keep `AWS_PROFILE` empty in production and use a workload role with prefix-scoped `s3:ListBucket`, object-scoped `s3:GetObject`, and applicable KMS permissions. The role also needs read access to the authentication object. Use the HTTPS frontend origin and a protected JWT signing secret in the host configuration.

Set `FINANCIAL_ENTITLEMENTS_JSON` in protected runtime configuration to a reviewed map of bank IDs to permitted account numbers, or configure `FINANCIAL_ENTITLEMENTS_FILE`. The API indexes matching object keys and billing coverage in memory. It reads the existing BA credit Parquet and year-wise bill-level Parquet objects (`DIM_BILL_YYYY_masked.parquet`) through DuckDB, with spilling and the external file cache disabled. Authentication rows also stay in memory. The first coverage scan for a changed annual Parquet file may take time. Failed source reads return an unavailable response when the API cannot confirm a match.

The bill-level Parquet reader expects `account_no`, `bill_seq`, `bill_version`, `invoice_no`, `bill_dtm`, `payment_due_dtm`, `bill_settled_dtm`, `balance_fwd_amt`, `invoice_net_amt`, `outstanding_debt_amt`, and `payments_amt`. Set `FINANCIAL_BILLING_ACCOUNT_LINK_VERIFIED=true` only after confirming the account mapping with the data owner. All year-wise Parquet files matching `DIM_BILL_YYYY_masked.parquet` are indexed. Production authentication requires hashed passwords in the S3 authentication CSV.

Set `FINANCIAL_DATA_SOURCE=s3` to enable the older disk-backed synchronization mode. Default is `disabled`. Both S3 modes list `S3_BILLING_PREFIX` (`Billing data/`) and `S3_CREDIT_PREFIX` (`Credit_Details/`) with pagination and look for the exact `S3_CUSTOMER_INSIGHTS_KEY` (`customer-insights/customer_insights.csv`). Filenames are matched to the documented patterns and credit periods sort numerically. [AWS listing permissions](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html)

Place a reviewed bank-to-account JSON map outside the application tree with restricted access, then set `FINANCIAL_ENTITLEMENTS_FILE` to its path. For example, `{"001":["000123","000124"]}` is a synthetic policy. A missing, invalid, or empty policy denies access. Set the verification switches only after reviewing production profiles and obtaining the data owner's approval. Real data is never exposed through synthetic mode.

- `BILLING_CACHE_REFRESH_INTERVAL_SECONDS`, `CREDIT_CACHE_REFRESH_INTERVAL_SECONDS`, and `FINANCIAL_CACHE_MAX_STALENESS_SECONDS` independently schedule refresh and bound stale access.
- `FINANCIAL_CACHE_DIR` and `DUCKDB_TEMP_DIR` control protected data/spill storage. Keep them on encrypted storage outside any web root. Keep the authentication cache separate.
- `DUCKDB_MEMORY_LIMIT` is per connection. Conversion is single-writer and DuckDB spills to disk. Account lookups use independent connections and Parquet filters.
- `BILLING_DATE_FORMAT` and `BILLING_DUE_DATE_FORMAT` are strict parse formats. Defaults follow the brief's month/day/year example and are pending production verification.
- `FINANCIAL_BILLING_GRAIN` and `FINANCIAL_BILLING_ACCOUNT_LINK_VERIFIED` gate legacy billing calculations. `DEFAULT_ANALYSIS_PERIOD_MONTHS` sets the default for the selected period metrics. The response includes both 12-month and 60-month insight windows.

Sync uses conditional S3 reads, local versioned artifacts and atomically published manifests. Numeric Parquet row groups are sorted for account filtering, and lookups skip billing files outside the selected months. Unchanged files are reused and each published group remains available until its freshness limit. Run one application process per cache root. Stop it before pruning artifact generations. Data requests do not trigger synchronization.

On EC2, size memory and network throughput for direct Parquet scans and DuckDB query concurrency. The implementation checks free space before downloads and normalization; production volume and RAM sizing still require a full-data benchmark. S3 listing and retrieval incur request or storage-class charges. Incremental reads and a longer refresh interval reduce request and transfer volume. [AWS S3 pricing](https://aws.amazon.com/s3/pricing/)

Run `python -m scripts.benchmark_financial --iterations 30` for measured synthetic warm and cold timings. See the report for limitations.

FastAPI authentication for TelcoCrib. The service reads either a private S3 object or an explicitly selected local synthetic CSV. It validates a snapshot, persists a sanitized cache copy, and answers authentication queries from an in-memory DuckDB table. There is no persistent application database.

## Run on Python 3.12

Run these PowerShell commands from `Telco Crib/backend/`. Use Python 3.12.4 or later in the 3.12 series.

```powershell
python3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
New-Item -ItemType Directory -Path local-data -Force
python -m scripts.make_synthetic_csv local-data/synthetic-auth.csv
$env:AUTH_DATA_SOURCE = 'local'
$env:LOCAL_AUTH_CSV_PATH = 'local-data/synthetic-auth.csv'
$env:JWT_SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(32))"
python -m app.main
```

Use `py -3.12` for the first line if your installation uses the Windows Python launcher. On Linux or macOS, use `source .venv/bin/activate`, `mkdir -p local-data`, and `export` the same variables. For repeated runs, copy `.env.example` to `.env` and set the source, local path, and a fresh signing secret there. Real secrets belong in protected runtime configuration.

- API base: `http://127.0.0.1:8000/api/v1`
- Swagger: `http://127.0.0.1:8000/docs` in development
- Synthetic email: `analyst@example.test`
- Synthetic password: `TelcoCrib-demo-only-2026!`

## API

| Method and path | Behavior |
| --- | --- |
| `POST /api/v1/auth/login` | Accepts JSON `email` and `password`. Returns a bearer JWT and user profile. |
| `GET /api/v1/auth/me` | Requires `Authorization: Bearer <token>`. Checks the account against the current validated snapshot. |
| `GET /api/v1/health` | Returns `{"status":"ok"}` while the app is running. |
| `GET /api/v1/ready` | Returns `{"status":"ready"}`, or HTTP 503 with `{"status":"not_ready"}`. |

```powershell
$api = 'http://127.0.0.1:8000/api/v1'
$credentials = @{email='analyst@example.test';password='TelcoCrib-demo-only-2026!'} | ConvertTo-Json
$login = Invoke-RestMethod -Method Post -Uri "$api/auth/login" -ContentType 'application/json' -Body $credentials
Invoke-RestMethod -Uri "$api/auth/me" -Headers @{Authorization = "Bearer $($login.access_token)"}
```

Example login response, with a placeholder for the token:

```json
{
  "success": true,
  "message": "Login successful",
  "access_token": "<signed token>",
  "token_type": "bearer",
  "expires_in": 900,
  "user": {
    "bank_id": "001",
    "bank_name": "Example Bank",
    "email": "analyst@example.test",
    "status": "active"
  }
}
```

`/auth/me` returns the profile object directly. HTTP 401 is generic for unknown, inactive, and incorrect credentials. HTTP 413 means the request exceeded 4 KiB. HTTP 422 means invalid request data, 429 requests a retry after the rate window, and 503 means authentication is currently unavailable, such as during a dependency outage. Login limits are 8 attempts per normalized email and 30 per client IP per one-minute window.

### React integration contract

The React app uses this API by default. Start Vite from the sibling `../Frontend` directory with `npm run dev` and start the backend on port 8000 with `python -m app.main`. Vite proxies `/api/v1` to the backend. In production, forward `/api/v1/` to the backend on the same HTTPS origin, or set `VITE_API_BASE_URL` at build time and allow the frontend origin through CORS.

The browser sends the email and password to `/auth/login` and confirms the profile via bearer-authenticated `/auth/me`. The token stays in memory, so a full reload requires a fresh sign-in. Logout discards the browser's token. The backend still checks token expiry and current account status whenever it receives a protected request.

## Configuration

| Settings | Purpose |
| --- | --- |
| `APP_NAME`, `APP_ENV`, `APP_HOST`, `APP_PORT`, `LOG_LEVEL` | App identity, environment, bind address and port, and sanitized log verbosity. |
| `AUTH_DATA_SOURCE`, `LOCAL_AUTH_CSV_PATH` | Select `s3` or explicitly opt into a local synthetic file outside production. |
| `ALLOW_LEGACY_S3_PASSWORDS` | Defaults to false. Set true only to test the existing plaintext S3 dataset with `APP_ENV=development`, `AUTH_DATA_SOURCE=s3`, and a loopback bind address. |
| `AWS_REGION`, `AWS_PROFILE`, `S3_BUCKET_NAME`, `S3_AUTH_OBJECT_KEY` | AWS provider settings. An empty profile uses the SDK's default credential chain. |
| `DATA_CACHE_DIR`, `CACHE_REFRESH_INTERVAL_SECONDS`, `CACHE_MAX_STALENESS_SECONDS` | Dedicated cache root, refresh interval (60 seconds), and maximum age since the source last confirmed the dataset (300 seconds). |
| `JWT_SECRET_KEY`, `JWT_ALGORITHM`, `JWT_ISSUER`, `JWT_AUDIENCE`, `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | Generate the key with `secrets.token_urlsafe(32)`. HS256 is the allowed algorithm. Expiry defaults to 15 minutes. |
| `CORS_ALLOWED_ORIGINS` | JSON array of explicit origins with no trailing slashes. Use HTTPS origins in production, or `[]` for same-origin deployment. |

## Private S3 setup

The configured object is `s3://slt-telcocrib-backend-data/authontication/authentication.csv` in `eu-north-1`. The key spelling is intentional. For local development, use an authorized, preferably short-lived AWS CLI profile (for IAM Identity Center, use `aws configure sso --profile telcocrib-dev` and `aws sso login --profile telcocrib-dev`). Set `AWS_PROFILE=telcocrib-dev` and `AUTH_DATA_SOURCE=s3`. Production uses the default SDK chain with an attached EC2 role and no configured profile or static credentials. The app only makes a conditional S3 read. It treats a matching ETag as confirmation that the loaded dataset is current. [S3 GetObject API](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html)

The runtime role's S3 identity policy can be scoped to this one object. [S3 API permissions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-with-s3-policy-actions.html)

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": "s3:GetObject",
    "Resource": "arn:aws:s3:::slt-telcocrib-backend-data/authontication/authentication.csv"
  }]
}
```

If the object uses a customer-managed KMS key, confirm the required decrypt permission and key policy with the AWS administrator. S3 can report a missing key as access denied when the role cannot list the bucket. Check the key with the administrator rather than widening the runtime role. [S3 GetObject permissions and failure behavior](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html)

### Credential migration

The CSV must contain `bank_id,bank_name,email,password,status,client_secret`. IDs and normalized emails must be unique. Use stable bank IDs, never reassigning one to a different account. Only `active` is permitted to log in. Production requires supported Argon2id hashes for all records. With the explicit loopback-only development switch, the service can read an existing S3 CSV with plaintext passwords and derives hashes in memory before building its cache. It drops `client_secret` from the cache and all responses.

1. An authorized administrator rotates weak or exposed passwords and prepares a replacement input CSV on encrypted, restricted local storage.
2. Run `python -m scripts.hash_auth_csv /private/input.csv /private/replacement.csv` with a new destination. The utility hashes plaintext values locally, retains approved Argon2id hashes, and validates the dataset. Keep both files private. On Windows, use a directory whose ACL permits only the operator and administrators.
3. Using a separate authorized administrative role, review and replace the private S3 object at the exact key above. Check readiness after a refresh. Retire old plaintext copies, including retained object versions, under the organization's retention policy. The application role has read access only.

For the cache, the app creates a private per-process directory and swaps the sanitized CSV atomically. It serves the last good snapshot only while a transient error falls inside the staleness limit. Invalid replacements, missing objects, or denied access make authentication unavailable immediately when detected. A restart requires a fresh valid read from the configured source. Keep the cache root on encrypted storage with restricted access. An abrupt process kill may leave a private cache subdirectory to clean up.

## Docker and EC2

```text
docker build -t telcocrib-backend .
```

For local Compose, generate `tests/fixtures/synthetic-auth.csv` with `python -m scripts.make_synthetic_csv tests/fixtures/synthetic-auth.csv`. The synthetic fixture needs to be readable by container UID 10001 on bind mounts. On Linux you can use `chmod 644 tests/fixtures/synthetic-auth.csv` for this disposable synthetic file. Set a generated `JWT_SECRET_KEY` in `.env`, then run `docker compose up --build`. The image excludes fixtures and credentials. The local service is published only on loopback.

For EC2, attach the read-only instance profile and require IMDSv2. Ensure the Docker network can reach IMDSv2 through the instance metadata response hop setting. Use a dedicated host directory on an encrypted EBS volume, owned by UID/GID 10001 with mode 0700. Inject the JWT key from protected runtime configuration. Bind the container port to localhost on the host, and put an HTTPS reverse proxy in front:

```sh
docker run --init --restart unless-stopped \
  --env-file /etc/telcocrib/backend.env \
  -p 127.0.0.1:8000:8000 \
  --mount type=bind,source=/var/lib/telcocrib,target=/var/lib/telcocrib \
  telcocrib-backend
```

For these defaults set `APP_HOST=0.0.0.0` inside the container, keep `APP_PORT=8000`, and keep `DATA_CACHE_DIR=/var/lib/telcocrib`. Set `APP_ENV=production`, `AUTH_DATA_SOURCE=s3`, and either an explicit HTTPS frontend origin or an empty CORS list. Expose only the HTTPS proxy to users. Set request-size and timeout limits at the proxy as well. Preserve client-IP rate limiting by configuring Uvicorn's `FORWARDED_ALLOW_IPS` with the specific trusted proxy address as seen from the container. Configure the proxy to overwrite forwarded headers. Avoid wildcard trust. [Uvicorn proxy settings](https://www.uvicorn.org/settings/#http)

Run one worker on one instance in Phase 1. Each process has its own in-memory rate limits and independently refreshed snapshot. Coordinate both before adding workers or instances. Monitor both liveness and readiness. Short outages can delay deactivation until the configured freshness deadline. The access token remains valid until expiry if an account stays active. Password changes alone do not revoke tokens already issued.

## Code and tests

- `app/api/`: versioned routes and the reusable authenticated-user dependency.
- `app/services/`: S3 and local snapshots, secure cache refresh, and login orchestration.
- `app/repositories/`: parameterized DuckDB access. `app/core/` and `app/middleware/` cover config, tokens, sanitized errors and logging, and request limits.
- `scripts/`: offline data preparation and a synthetic fixture generator.
- `tests/`: synthetic API, data validation, S3 stubs, caching, and token checks.

Run `python -m pytest -q`. Tests use local synthetic data and mock S3 calls.

- **Startup fails:** confirm the signing key and config values. The service deliberately reports a generic configuration error rather than logging values.
- **Health is green and readiness fails:** check sanitized event codes, the S3 profile or role, the exact key, CSV schema, Argon2id format, and cache-directory permissions.
- **React cannot sign in:** verify the versioned URL, request field name, and origin including scheme and port. Open Swagger in development to test the API independently.
