# TelcoCrib frontend

TelcoCrib is the Customer Credit Intelligence System for SLT-MOBITEL analysts. The protected workspace provides customer lookup, a credit-first financial overview, and monthly billing and credit history.

The JavaScript stack is React, Vite, Tailwind CSS, React Router, Axios, React Context, React Hook Form, Zod, and Lucide. ESLint and Prettier cover code quality and formatting. Playwright verifies the browser flow.

## Run locally

Use Node.js 22.13+ on the 22.x line, or Node.js 24 or later.

```sh
npm install
npm run dev
```

Open the URL printed by Vite. The sign-in form uses the Python backend by default. Start it in a second terminal from the sibling `../backend` directory with `python -m app.main` after following the [backend setup](../backend/README.md). Vite forwards `/api/v1` to `http://127.0.0.1:8000`.

- With `AUTH_DATA_SOURCE=s3`, sign in with the email and password of an active account from the configured authentication CSV. The S3 dataset must contain Argon2id hashes.
- With the generated local synthetic CSV, sign in as `analyst@example.test` with `TelcoCrib-demo-only-2026!`.

Correct credentials open `/financial-overview`. Invalid credentials open `/login-error`. Blank fields show inline feedback. The bearer token is kept in memory. Logout, token expiry, and a full page refresh return you to sign-in.

For live lookups, run the backend in `FINANCIAL_DATA_SOURCE=s3_direct` mode with bank-to-account entitlements. Search by exact billing account, CR number, or product serial number. The backend controls which identifier mappings are enabled. Historical Analysis supports six- and twelve-month windows for the selected account.

## Configuration and production

Copy `.env.example` to `.env.local` to override defaults, then restart Vite. The default API base is `/api/v1`. For frontend-only work, set `VITE_USE_MOCK_AUTH=true` explicitly and use `admin@telcocrib.test` / `Admin@123`. Mock sessions survive refresh within that tab. Production builds always use the real API.

```sh
npm run build
npm run preview
```

Serve `dist/` with an HTML fallback to `index.html` for frontend routes. Route `/api/v1/` to the backend through the same HTTPS origin. If the API has a separate origin, set `VITE_API_BASE_URL` before building and allow the frontend origin through the backend's CORS settings.

### Python API contract

The browser sends `{ email, password }` to `POST /auth/login`, then sends the returned bearer token to `GET /auth/me` and displays the verified profile. Financial Overview uses `POST /customers/overview`. Historical Analysis requests the same endpoint with `include_history: true` and the selected `period_months`. Logout clears the token from the browser. The backend enforces JWT validity, active account status, and financial entitlements on protected requests.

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
