# TelcoCrib API Changes — Frontend Handover

**Branch:** `feature/telcocrib-backend-updates`  
**API version:** `/api/v1`  
**Local base URL:** `http://127.0.0.1:8000`  
**Swagger UI:** `http://127.0.0.1:8000/docs`

This document describes the API routes and request/response contracts implemented in this branch. Use the live Swagger schema as the final reference if the implementation changes.

## 1. Authentication

### Login

`POST /api/v1/auth/login`

Request:

```json
{
  "email": "bank.user@example.com",
  "password": "your-password"
}
```

Successful response (`200`):

```json
{
  "success": true,
  "message": "Login successful",
  "access_token": "<JWT access token>",
  "token_type": "bearer",
  "expires_in": 900,
  "user": {
    "bank_id": "001",
    "bank_name": "Example Bank",
    "email": "bank.user@example.com",
    "status": "active"
  }
}
```

The `expires_in` value is in seconds and is determined by backend configuration. Do not hard-code the example value.

### Current authenticated user

`GET /api/v1/auth/me`

Header:

```http
Authorization: Bearer <access_token>
```

Returns the current user profile:

```json
{
  "bank_id": "001",
  "bank_name": "Example Bank",
  "email": "bank.user@example.com",
  "status": "active"
}
```

Protected endpoints require the bearer token. If the token is missing or invalid, the API returns `401`.

## 2. Customer search

`POST /api/v1/customers/search`

Requires authentication. This performs an exact identifier lookup and returns account choices the authenticated bank is allowed to access.

Request:

```json
{
  "identifier_type": "account_number",
  "identifier": "000123"
}
```

Allowed `identifier_type` values:

- `account_number`
- `cr_number`
- `product_serial_num`

Response (`200`):

```json
{
  "accounts": [
    {
      "account_number": "000123",
      "cr_number": null
    }
  ]
}
```

Use the returned `account_number` in the overview request. A CR-number or product lookup can return more than one account choice.

## 3. Customer financial overview

`POST /api/v1/customers/overview`

Requires authentication and returns credit information, billing indicators, insight periods, and data coverage.

Request fields:

| Field | Type | Required | Notes |
|---|---|---:|---|
| `identifier_type` | string | No | `account_number`, `cr_number`, or `product_serial_num`. Defaults to `account_number`. |
| `identifier` | string | One identifier required | Exact identifier value. |
| `account_number` | string | One identifier required | Alternative to `identifier`; only for account-number lookup. |
| `period_months` | integer | No | Currently accepts `6` or `12`. Defaults to backend setting (normally 12). |
| `as_of_month` | string | No | Month in `YYYY-MM` format. |
| `include_history` | boolean | No | Defaults to `false`. History is allowed only with `section: "full"`. |
| `section` | string | No | `full` (default), `credit`, or `billing`. |

Exactly one of `identifier` and `account_number` must be supplied. If `account_number` is supplied, `identifier_type` must be `account_number`. Billing-only requests require an exact account number.

Example request:

```json
{
  "account_number": "000123",
  "period_months": 12,
  "include_history": false,
  "section": "full"
}
```

Response structure (`200`; values below are illustrative):

```json
{
  "customer": {
    "account_number": "000123",
    "cr_number": "CR-001"
  },
  "primary_metrics": {
    "credit_score": {
      "value": 48.125,
      "source": "credit snapshot source",
      "credit_scope": "account",
      "as_of_month": "2026-06",
      "data_status": "available",
      "reason": null,
      "warnings": []
    },
    "credit_rank": {
      "value": 2,
      "source": "credit snapshot source",
      "credit_scope": "account",
      "as_of_month": "2026-06",
      "data_status": "available",
      "reason": null,
      "warnings": []
    }
  },
  "secondary_metrics": {
    "payment_reliability_indicator": {
      "pri_percentage": 92.86,
      "opening_balance": 2000,
      "total_net_invoices": 12000,
      "total_recorded_payments": 13000,
      "total_financial_obligations": 14000,
      "period_start": "2025-07",
      "period_end": "2026-06",
      "expected_months": 12,
      "missing_months": [],
      "available_months": 12,
      "data_status": "available",
      "reason": null,
      "warnings": []
    },
    "billing_volatility": {
      "billing_volatility_percentage": 40.82,
      "average_monthly_invoice": 2000,
      "population_standard_deviation": 816.5,
      "period_start": "2025-07",
      "period_end": "2026-06",
      "expected_months": 12,
      "missing_months": [],
      "eligible_billing_months": 12,
      "data_status": "available",
      "reason": null,
      "warnings": []
    },
    "on_time_payment_ratio": null,
    "average_payment_delay": null
  },
  "insights": {
    "1_year": {
      "payment_reliability_indicator": { "pri_percentage": 92.86, "data_status": "available" },
      "billing_volatility": { "billing_volatility_percentage": 40.82, "data_status": "available" },
      "on_time_payment_ratio": { "otpr_percentage": null, "on_time_bills": 0, "total_billed_cycles": 0, "data_status": "unavailable", "reason": "bill_level_parquet_required" },
      "average_payment_delay": { "average_payment_delay_days": null, "total_settled_bills": 0, "data_status": "unavailable", "reason": "bill_level_parquet_required" }
    },
    "5_year": {
      "payment_reliability_indicator": { "pri_percentage": 88.4, "data_status": "available" },
      "billing_volatility": { "billing_volatility_percentage": 35.2, "data_status": "available" },
      "on_time_payment_ratio": { "otpr_percentage": null, "on_time_bills": 0, "total_billed_cycles": 0, "data_status": "unavailable", "reason": "bill_level_parquet_required" },
      "average_payment_delay": { "average_payment_delay_days": null, "total_settled_bills": 0, "data_status": "unavailable", "reason": "bill_level_parquet_required" }
    }
  },
  "coverage": {
    "requested_period_months": 12,
    "requested_as_of_month": null,
    "billing_as_of_month": "2026-06",
    "credit_snapshot_month": "2026-06",
    "available_billing_months": [],
    "missing_billing_months": [],
    "billing_cache": {
      "data_status": "available",
      "snapshot_time": null,
      "periods": [],
      "last_refresh_error": null
    },
    "credit_cache": {
      "data_status": "available",
      "snapshot_time": null,
      "periods": [],
      "last_refresh_error": null
    },
    "warnings": []
  },
  "history": null
}
```

**Important response notes:**

- The actual `insights.1_year` and `insights.5_year` objects contain the same metric groups as `secondary_metrics`: PRI, billing volatility (CV), OTPR, and APD. Their values and availability depend on the configured data source and data coverage. The numeric values above are illustrative only. Use Swagger or a live response for actual values and complete nested fields.
- `secondary_metrics` represents the selected overview period. `period_months` currently accepts 6 or 12; the separate `insights` map is generated for 1 year and 5 years.
- Metric values can be `null`. Always inspect each metric's `data_status` (`available`, `partial`, `unavailable`, `stale`, or `invalid_data`) and optional `reason`/ `warnings`; do not treat a missing value as zero.
- If `include_history: true`, `history` is an array of month-by-month entries. Each entry can include `month`, `credit`, `invoice`, `payments`, `opening_balance`, and `outstanding_balance`.
- Credit values can be unavailable while billing indicators are still returned.
- The API restricts lookup to the authenticated bank's configured account entitlements.

## 4. Financial data availability

`GET /api/v1/data/availability`

Requires authentication. Reports the readiness and freshness state of the financial datasets.

Response fields:

- `ready`
- `billing`
- `credit_ba`
- `credit_cr`
- `customer_insights`
- `billing_grain`
- `billing_account_link_verified`
- `cr_lookup_verified`
- `product_lookup_verified`

Each dataset status includes `data_status`, `snapshot_time`, `periods`, and `last_refresh_error`. Do not expose internal error details directly to end users.

## 5. Health and readiness

These endpoints do not require a user bearer token.

| Method | Path | Success / behavior |
|---|---|---|
| GET | `/api/v1/health` | `200 {"status":"ok"}` while the process is running. |
| GET | `/api/v1/ready` | `200 {"status":"ready"}` when the authentication cache is ready; otherwise `503 {"status":"not_ready"}`. |

Financial dataset readiness is reported separately by the authenticated `/api/v1/data/availability` endpoint.

## 6. Common error responses

Financial lookup errors use this response shape:

```json
{
  "code": "account_not_found",
  "detail": "No accessible account matches that identifier.",
  "accounts": []
}
```

Relevant HTTP statuses:

| Status | Meaning |
|---:|---|
| 401 | Missing/invalid authentication or login credentials. |
| 403 | Bank has no configured financial lookup access. |
| 404 | No accessible account matches the supplied identifier. |
| 409 | Account selection is ambiguous; inspect the returned `accounts` array. |
| 413 | Request body exceeds the configured request-size limit. |
| 422 | Invalid request fields or unsupported/unverified lookup mapping. |
| 429 | Rate limit reached; retry after a short delay. |
| 503 | Required authentication/financial data is unavailable, stale, or temporarily busy. |

The exact `code` and `detail` depend on the failure. Handle status codes and response bodies; do not rely on one fixed error message.

## 7. Frontend integration flow

1. Call `POST /api/v1/auth/login` with the bank user's credentials.
2. Keep the returned `access_token` in memory and send it as `Authorization: Bearer <token>` on protected requests.
3. Optionally call `GET /api/v1/auth/me` to confirm the session/profile.
4. Call `POST /api/v1/customers/search` with the selected identifier type and exact identifier.
5. Let the user choose an account if multiple account choices are returned.
6. Call `POST /api/v1/customers/overview` with the chosen `account_number` and requested options.
7. Display metric values together with their `data_status`, coverage, and warnings.
8. Use `GET /api/v1/data/availability` when the UI needs to show financial dataset readiness.
9. On logout, discard the in-memory token. If the page reloads and the token was not persisted, ask the user to sign in again.

Example protected request header:

```http
Authorization: Bearer <access_token>
Content-Type: application/json
```

## 8. Local development

Run the backend from the `backend` directory:

```powershell
python -m app.main
```

Then open:

- Swagger UI: `http://127.0.0.1:8000/docs`
- API base: `http://127.0.0.1:8000/api/v1`

Use the team's approved local/test credentials and data setup. Never put real passwords, JWT signing secrets, AWS credentials, customer records, CSV/Parquet files, or the DuckDB database in this documentation or in Git.

## 9. Contract verification note

This handover is based on the API route and Pydantic schema code in this branch. Before frontend release, run the backend and verify the live request/response schemas in `/docs`, especially the nested `insights` payload and which metrics are available for the selected data source.
