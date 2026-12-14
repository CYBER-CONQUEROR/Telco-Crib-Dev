import {
  Activity,
  ArrowRight,
  ChartNoAxesCombined,
  ChartSpline,
  CircleAlert,
  FileSearch,
  Gauge,
  LayoutGrid,
  LogOut,
  Search,
  Trophy,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import LoadingSpinner from "../../components/common/LoadingSpinner";
import { useAuth } from "../../hooks/useAuth";
import { authService } from "../../services/authService";
import FinancialHistory from "./FinancialHistory";
import {
  formatMoney,
  formatMonth,
  formatValue,
  statusLabel,
} from "./financialFormat";
import "./financial.css";

const overviewPath = "/financial-overview";
const historyPath = overviewPath + "/history";

function getOverview(data, signal) {
  return authService.authorizedRequest({
    method: "post",
    url: "/customers/overview",
    data,
    signal,
    timeout: 180000,
  });
}

function sessionExpired(error) {
  return error.code === "UNAUTHORIZED" || error.response?.status === 401;
}

function requestMessage(error) {
  if (error.code === "MOCK_SESSION") return error.message;
  if (error.response?.status === 404)
    return "No accessible account matches that identifier.";
  if (typeof error.response?.data?.detail === "string")
    return error.response.data.detail;
  if (error.code === "ECONNABORTED")
    return "The lookup took too long. Try again.";
  return "The financial service is unavailable. Try again in a moment.";
}

function CreditCard({ title, metric, icon: Icon }) {
  return (
    <section className="desk-credit" aria-label={title}>
      <div className="desk-credit-heading">
        <Icon size={20} />
        <h2>{title}</h2>
      </div>
      <div className="desk-credit-value">{formatValue(metric.value)}</div>
      <p>
        {metric.as_of_month
          ? `Recorded ${formatMonth(metric.as_of_month)}`
          : statusLabel[metric.data_status]}
      </p>
      {metric.warnings?.map((warning) => (
        <p key={warning}>{warning}</p>
      ))}
    </section>
  );
}

function SecondaryCard({ title, value, metric, description, children }) {
  return (
    <section className="desk-card desk-metric">
      <div className="desk-metric-heading">
        <h3>{title}</h3>
        <span className={`desk-status desk-status-${metric.data_status}`}>
          {statusLabel[metric.data_status]}
        </span>
      </div>
      <div className="desk-metric-value">
        {value == null ? "—" : formatValue(value) + "%"}
      </div>
      <p>{description}</p>
      <dl>{children}</dl>
      {metric.warnings?.map((warning) => (
        <p className="desk-metric-warning" key={warning}>
          {warning}
        </p>
      ))}
    </section>
  );
}

function FinancialSummary({ result, billing, retryBilling }) {
  const { customer, primary_metrics: credit } = result;
  const coverage = billing?.data?.coverage;
  const pri = billing?.data?.secondary_metrics.payment_reliability_indicator;
  const volatility = billing?.data?.secondary_metrics.billing_volatility;

  return (
    <>
      <section className="desk-card desk-account" aria-label="Account details">
        <div>
          <span>Billing account</span>
          <strong>{customer.account_number}</strong>
        </div>
        <div>
          <span>Customer reference</span>
          <strong>{formatValue(customer.cr_number)}</strong>
        </div>
        <div>
          <span>Latest billing month in view</span>
          <strong>{formatMonth(coverage?.billing_as_of_month)}</strong>
        </div>
        <Link to={historyPath} className="desk-secondary">
          View history <ArrowRight size={17} />
        </Link>
      </section>
      <div className="desk-credit-grid">
        <CreditCard
          title="Credit score"
          metric={credit.credit_score}
          icon={Gauge}
        />
        <CreditCard
          title="Credit rank"
          metric={credit.credit_rank}
          icon={Trophy}
        />
      </div>
      <div className="desk-section-heading">
        <h2>Billing indicators</h2>
        {coverage && (
          <p>
            {coverage.available_billing_months.length} of{" "}
            {coverage.requested_period_months} billing months available
          </p>
        )}
      </div>
      {billing?.loading && (
        <p className="desk-notice" role="status">
          <LoadingSpinner /> Loading billing indicators from S3…
        </p>
      )}
      {billing?.error && (
        <div className="desk-notice desk-error" role="alert">
          <CircleAlert size={18} /> {billing.error}
          <button className="desk-secondary" onClick={retryBilling}>
            Retry billing
          </button>
        </div>
      )}
      {pri && volatility && (
        <div className="desk-secondary-grid">
          <SecondaryCard
            title="Payment reliability"
            value={pri.pri_percentage}
            metric={pri}
            description="Recorded payments as a share of the opening balance plus net invoices."
          >
            <div>
              <dt>Recorded payments</dt>
              <dd>{formatMoney(pri.total_recorded_payments)}</dd>
            </div>
            <div>
              <dt>Total obligations</dt>
              <dd>{formatMoney(pri.total_financial_obligations)}</dd>
            </div>
          </SecondaryCard>
          <SecondaryCard
            title="Billing volatility"
            value={volatility.billing_volatility_percentage}
            metric={volatility}
            description="Month-to-month variation in net invoice amounts."
          >
            <div>
              <dt>Average net invoice</dt>
              <dd>{formatMoney(volatility.average_monthly_invoice)}</dd>
            </div>
            <div>
              <dt>Eligible billing months</dt>
              <dd>{volatility.eligible_billing_months}</dd>
            </div>
          </SecondaryCard>
        </div>
      )}
    </>
  );
}

export default function FinancialOverviewPage() {
  const { user, logout } = useAuth();
  const { section } = useParams();
  const history = section === "history";
  const [identifierType, setIdentifierType] = useState("account_number");
  const [identifier, setIdentifier] = useState("");
  const [result, setResult] = useState(null);
  const [billing, setBilling] = useState(null);
  const [choices, setChoices] = useState([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [period, setPeriod] = useState(6);
  const [historyResponse, setHistoryResponse] = useState(null);
  const [historyRetry, setHistoryRetry] = useState(0);
  const currentSearch = useRef(null);
  const account = result?.customer.account_number;
  const loadedHistory =
    historyResponse &&
    historyResponse.account === account &&
    historyResponse.period === period &&
    historyResponse.attempt === historyRetry
      ? historyResponse
      : null;

  useEffect(() => () => currentSearch.current?.abort(), []);

  useEffect(() => {
    if (!history || !account || loadedHistory) return;
    const request = new AbortController();
    getOverview(
      { account_number: account, period_months: period, include_history: true },
      request.signal,
    ).then(
      (data) => {
        if (!request.signal.aborted)
          setHistoryResponse({ account, period, attempt: historyRetry, data });
      },
      (failure) => {
        if (request.signal.aborted) return;
        if (sessionExpired(failure)) {
          void logout();
          return;
        }
        setHistoryResponse({
          account,
          period,
          attempt: historyRetry,
          error: requestMessage(failure),
        });
      },
    );
    return () => request.abort();
  }, [history, account, period, loadedHistory, historyRetry, logout]);

  async function loadBilling(accountNumber, signal) {
    setBilling({ loading: true });
    try {
      const data = await getOverview(
        { account_number: accountNumber, section: "billing" },
        signal,
      );
      if (signal.aborted) return;
      if (
        data.coverage.billing_cache &&
        data.coverage.billing_cache.data_status !== "available"
      ) {
        setBilling({
          error: "Billing records are still loading. Try again shortly.",
        });
      } else {
        setBilling({ data });
      }
    } catch (failure) {
      if (signal.aborted) return;
      if (sessionExpired(failure)) {
        await logout();
        return;
      }
      setBilling({ error: requestMessage(failure) });
    }
  }

  async function lookup(body) {
    currentSearch.current?.abort();
    const request = new AbortController();
    currentSearch.current = request;
    setError("");
    setChoices([]);
    setResult(null);
    setBilling(null);
    setHistoryResponse(null);
    setPending(true);
    try {
      const data = await getOverview(
        { ...body, section: "credit" },
        request.signal,
      );
      if (!request.signal.aborted) {
        setResult(data);
        void loadBilling(data.customer.account_number, request.signal);
      }
    } catch (failure) {
      if (request.signal.aborted) return;
      if (sessionExpired(failure)) {
        await logout();
        return;
      }
      const options = failure.response?.data?.accounts;
      if (failure.response?.status === 409 && options?.length)
        setChoices(options);
      else setError(requestMessage(failure));
    } finally {
      if (!request.signal.aborted) setPending(false);
    }
  }

  async function handleLogout() {
    try {
      await logout();
    } catch (failure) {
      setError(failure.message);
    }
  }

  function submit(event) {
    event.preventDefault();
    if (!identifier.trim()) {
      setError("Enter an identifier to search.");
      return;
    }
    void lookup({
      identifier: identifier.trim(),
      identifier_type: identifierType,
    });
  }

  if (section && !history) {
    return (
      <main className="desk-main">
        <Link to={overviewPath}>Return to Financial Overview</Link>
      </main>
    );
  }

  return (
    <div className="desk">
      <header className="desk-header">
        <div className="desk-header-inner">
          <Link className="desk-brand" to={overviewPath}>
            <span>
              <Activity size={21} />
            </span>
            <div>
              TelcoCrib<small>SLT-MOBITEL</small>
            </div>
          </Link>
          <nav aria-label="Workspace">
            <Link
              to={overviewPath}
              aria-current={!history ? "page" : undefined}
            >
              <LayoutGrid size={16} /> <span>Financial Overview</span>
            </Link>
            <Link to={historyPath} aria-current={history ? "page" : undefined}>
              <ChartNoAxesCombined size={16} /> <span>Historical Analysis</span>
            </Link>
          </nav>
          <div className="desk-profile">
            <span className="desk-bank">
              {user.bank_name && <strong>{user.bank_name}</strong>}
              <span>{user.email}</span>
            </span>
            <button className="desk-secondary" onClick={handleLogout}>
              <LogOut size={16} /> Logout
            </button>
          </div>
        </div>
      </header>
      <main className="desk-main">
        <div className="desk-page-heading">
          <h1>{history ? "Historical Analysis" : "Financial Overview"}</h1>
          <p>
            {history
              ? "Review recorded credit snapshots and monthly billing activity."
              : "Look up a customer’s recorded credit and billing indicators."}
          </p>
        </div>
        {!history && (
          <form className="desk-card desk-search" onSubmit={submit}>
            <label className="desk-search-type">
              Search by
              <select
                value={identifierType}
                onChange={(event) => setIdentifierType(event.target.value)}
              >
                <option value="account_number">Billing account</option>
                <option value="cr_number">CR number</option>
                <option value="product_serial_num">
                  Product serial number
                </option>
              </select>
            </label>
            <label className="desk-search-field">
              Customer identifier
              <span>
                <Search size={18} />
                <input
                  value={identifier}
                  onChange={(event) => setIdentifier(event.target.value)}
                  placeholder="Enter an exact identifier"
                  maxLength={128}
                  autoComplete="off"
                />
              </span>
            </label>
            <button className="desk-primary" type="submit" disabled={pending}>
              {pending ? <LoadingSpinner /> : <Search size={17} />}{" "}
              {pending ? "Searching…" : "Search customer"}
            </button>
          </form>
        )}
        {error && (
          <p className="desk-notice desk-error" role="alert">
            <CircleAlert size={18} /> {error}
          </p>
        )}
        {!history && pending && (
          <p className="desk-notice" role="status">
            Looking up authorized account records…
          </p>
        )}
        {!history && choices.length > 0 && (
          <section className="desk-card desk-matches">
            <h2>Choose a billing account</h2>
            {choices.map((choice) => (
              <button
                className="desk-secondary"
                key={choice.account_number}
                onClick={() =>
                  lookup({ account_number: choice.account_number })
                }
              >
                {choice.account_number} <ArrowRight size={16} />
              </button>
            ))}
          </section>
        )}
        {!history && result && (
          <FinancialSummary
            result={result}
            billing={billing}
            retryBilling={() =>
              loadBilling(account, currentSearch.current.signal)
            }
          />
        )}
        {!history && !result && !pending && !choices.length && !error && (
          <section className="desk-card desk-empty">
            <span>
              <FileSearch size={30} />
            </span>
            <h2>Find a customer account</h2>
            <p>
              Enter an identifier to see the account’s credit score, credit
              rank, and billing indicators.
            </p>
          </section>
        )}
        {history && !result && (
          <section className="desk-card desk-empty">
            <span>
              <ChartSpline size={30} />
            </span>
            <h2>Select an account to view its history</h2>
            <Link className="desk-primary" to={overviewPath}>
              Financial Overview <ArrowRight size={16} />
            </Link>
          </section>
        )}
        {history && result && (
          <>
            <FinancialHistory
              result={loadedHistory?.data ?? result}
              period={period}
              setPeriod={setPeriod}
              loading={!loadedHistory}
            />
            {!loadedHistory && (
              <p className="desk-notice" role="status">
                <LoadingSpinner /> Loading historical records…
              </p>
            )}
            {loadedHistory?.error && (
              <div className="desk-notice desk-error" role="alert">
                <CircleAlert size={18} /> {loadedHistory.error}
                <button
                  className="desk-secondary"
                  onClick={() => setHistoryRetry((attempt) => attempt + 1)}
                >
                  Retry
                </button>
              </div>
            )}
            {loadedHistory?.data &&
              !Array.isArray(loadedHistory.data.history) && (
                <p className="desk-notice" role="status">
                  The connected API does not provide monthly records.
                </p>
              )}
          </>
        )}
      </main>
    </div>
  );
}
