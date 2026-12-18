# TelcoCrib frontend

TelcoCrib is the Customer Credit Intelligence System for SLT-MOBITEL analysts. The protected workspace provides customer lookup, a credit-first financial overview, and monthly billing and credit history.

The JavaScript stack is React, Vite, Tailwind CSS, React Router, Axios, React Context, React Hook Form, Zod, and Lucide. ESLint and Prettier cover code quality and formatting. Playwright verifies the browser flow.

## Run locally

Use Node.js 22.13+ on the 22.x line, or Node.js 24 or later.

```sh
npm ci
npm run dev
```

Open the URL printed by Vite. The sign-in form uses the Python backend by default. Start it in a second terminal from the sibling `../backend` directory with `python -m app.main` after following the [backend setup](../backend/README.md). Vite forwards `/api/v1` to `http://127.0.0.1:8000`.

- With `AUTH_DATA_SOURCE=s3`, sign in with the email and password of an active account from the configured authentication CSV. The S3 dataset must contain Argon2id hashes.
- With the generated local synthetic CSV, sign in as `analyst@example.test` with `TelcoCrib-demo-only-2026!`.

Correct credentials open `/financial-overview`. Invalid credentials open `/login-error`. Blank fields show inline feedback. The bearer token is kept in memory. Logout, token expiry, and a full page refresh return you to sign-in.

For lookups against the prepared data, follow the [shared DuckDB snapshot setup](../README.md#test-with-a-shared-duckdb-snapshot) and search by exact billing account number. **Customer Insights** highlights credit score and rank and compares the four payment indicators over 12 months and five years. Historical Analysis charts these six insights. Choose a range from three months to five years and hover, tap, or use the arrow keys on a focused chart to inspect an exact value.

## Configuration and production

Copy `.env.example` to `.env.local` to override defaults, then restart Vite. The default API base is `/api/v1`. For frontend-only work, set `VITE_USE_MOCK_AUTH=true` explicitly and use `admin@telcocrib.test` / `Admin@123`. Mock sessions survive refresh within that tab. Production builds always use the real API.

```sh
npm run build
npm run preview
```

Serve `dist/` with an HTML fallback to `index.html` for frontend routes. Route `/api/v1/` to the backend through the same HTTPS origin. If the API has a separate origin, set `VITE_API_BASE_URL` before building and allow the frontend origin through the backend's CORS settings.

### Python API contract

The browser sends `{ email, password }` to `POST /auth/login`, then sends the returned bearer token to `GET /auth/me` and displays the verified profile. Financial Overview requests credit and billing separately from `POST /customers/overview`. Historical Analysis requests the same endpoint with `include_history: true` and `period_months: 60`. Chart filters apply to the returned history in the browser. Logout clears the token from the browser. The backend enforces JWT validity, active account status, and configured lookup permissions on protected requests.

## Source layout

- `src/components/`, `src/layouts/`, and `src/index.css` contain shared UI, branding, and theme values.
- `src/pages/` and `src/routes/` contain screens and route protection.
- `src/context/` and `src/hooks/` manage authentication state. `src/services/` contains the Axios client, API adapter, error handling, and isolated mock. `src/utils/` contains the form schema.
- `tests/` covers sign-in, session behavior, responsive layout, and API failure handling.

## Checks

```sh
npm run lint
npm run format:check
npx playwright install chromium
npm test
```

To use an existing Edge installation, set `PLAYWRIGHT_CHANNEL=msedge` before running the tests. The test runner builds a production bundle to verify API behavior and development mock exclusion.
