import {
  Activity,
  ArrowRight,
  CalendarCheck,
  ChartNoAxesCombined,
  ChartSpline,
  CircleAlert,
  Clock3,
  FileSearch,
  Gauge,
  LayoutGrid,
  LogOut,
  Search,
  Trophy,
  Wallet,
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
    return "No accessible billing account matches that number.";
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

const billingIndicators = [
  {
    title: "Payment reliability",
    icon: Wallet,
    key: "payment_reliability_indicator",
    value: "pri_percentage",
    description: "Recorded payments as a share of total billed obligations.",
    details: [
      ["Recorded payments", "total_recorded_payments", formatMoney],
      ["Total obligations", "total_financial_obligations", formatMoney],
    ],
  },
  {
    title: "Billing volatility",
    icon: ChartSpline,
    key: "billing_volatility",
    value: "billing_volatility_percentage",
    description: "How much net invoice amounts vary from month to month.",
    details: [
      ["Average net invoice", "average_monthly_invoice", formatMoney],
      ["Eligible billing months", "eligible_billing_months"],
    ],
  },
  {
    title: "On-time payment ratio",
    icon: CalendarCheck,
    key: "on_time_payment_ratio",
    value: "otpr_percentage",
    description: "Share of eligible bills settled by their due date.",
    details: [
      ["On-time bills", "on_time_bills"],
      ["Eligible billing cycles", "total_billed_cycles"],
    ],
  },
  {
    title: "Average payment delay",
    icon: Clock3,
    key: "average_payment_delay",
    value: "average_payment_delay_days",
    unit: " days",
    description:
      "Days from due date to settlement. Negative values mean early payment.",
    details: [["Settled bills", "total_settled_bills"]],
  },
];

const billingPeriods = [
  { key: "1_year", label: "Last 12 months" },
  { key: "5_year", label: "Last 5 years" },
];

const unavailableReasons = {
  fewer_than_six_eligible_billing_cycles:
    "At least six eligible bills are required.",
  no_settled_bills: "No bills have both a due date and a settlement date.",
  bill_level_data_unavailable: "Bill-level records are required.",
};

function BillingComparison({ insights }) {
  return (
    <div className="desk-billing-grid">
      {billingIndicators.map(
        ({
          title,
          icon: Icon,
          key,
          value,
          unit = "%",
          description,
          details,
        }) => {
          const periods = billingPeriods.map((period) => ({
            ...period,
            metric: insights[period.key]?.[key],
          }));
          return (
            <section
              className="desk-card desk-indicator"
              key={key}
              aria-label={title}
            >
              <header className="desk-indicator-heading">
                <span className="desk-indicator-icon">
                  <Icon size={19} aria-hidden="true" />
                </span>
                <div>
                  <h3>{title}</h3>
                  <p>{description}</p>
                </div>
              </header>
              <div className="desk-indicator-periods">
                {periods.map(({ label, metric }) => {
                  const amount = metric?.[value];
                  const status = metric?.data_status ?? "unavailable";
                  const reason =
                    amount == null && unavailableReasons[metric?.reason];
                  return (
                    <div
                      className="desk-indicator-period"
                      role="group"
                      aria-label={label}
                      key={label}
                    >
                      <h4>{label}</h4>
                      {metric?.period_start && metric.period_end && (
                        <p className="desk-indicator-dates">
                          {formatMonth(metric.period_start)} –{" "}
                          {formatMonth(metric.period_end)}
                        </p>
                      )}
                      <strong className="desk-indicator-value">
                        {amount == null ? (
                          "—"
                        ) : (
                          <>
                            {formatValue(amount)}
                            <span>{unit}</span>
                          </>
                        )}
                      </strong>
                      <span className={`desk-status desk-status-${status}`}>
                        {statusLabel[status]}
                      </span>
                      {reason && (
                        <p className="desk-indicator-note">{reason}</p>
                      )}
                    </div>
                  );
                })}
              </div>
              <details className="desk-indicator-details">
                <summary>Calculation details</summary>
                {periods.map(({ label, metric }) => (
                  <div className="desk-indicator-breakdown" key={label}>
                    <h4>{label}</h4>
                    <dl>
                      {details.map(([name, field, format = formatValue]) => (
                        <div key={field}>
                          <dt>{name}</dt>
                          <dd>{format(metric?.[field])}</dd>
                        </div>
                      ))}
                    </dl>
                    {metric?.warnings?.map((warning) => (
                      <p className="desk-indicator-note" key={warning}>
                        {warning}
                      </p>
                    ))}
                  </div>
                ))}
              </details>
            </section>
          );
        },
      )}
    </div>
  );
}

function FinancialSummary({ result, billing, retryBilling }) {
  const { customer, primary_metrics: credit } = result;
  const coverage = billing?.data?.coverage;
  const insights = billing?.data?.insights;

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
      </div>
      {billing?.loading && (
        <p className="desk-notice" role="status">
          <LoadingSpinner /> Loading billing indicators…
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
      {insights && <BillingComparison insights={insights} />}
    </>
  );
}
export default function FinancialOverviewPage() {
  const { user, logout } = useAuth();
  const { section } = useParams();
  const history = section === "history";
  const [identifier, setIdentifier] = useState("");
  const [result, setResult] = useState(null);
  const [billing, setBilling] = useState(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [historyResponse, setHistoryResponse] = useState(null);
  const [historyRetry, setHistoryRetry] = useState(0);
  const currentSearch = useRef(null);
  const account = result?.customer.account_number;
  const loadedHistory =
    historyResponse &&
    historyResponse.account === account &&
    historyResponse.attempt === historyRetry
      ? historyResponse
      : null;

  useEffect(() => () => currentSearch.current?.abort(), []);

  useEffect(() => {
    if (!history || !account || loadedHistory) return;
    const request = new AbortController();
    getOverview(
      { account_number: account, period_months: 60, include_history: true },
      request.signal,
    ).then(
      (data) => {
        if (!request.signal.aborted)
          setHistoryResponse({ account, attempt: historyRetry, data });
      },
      (failure) => {
        if (request.signal.aborted) return;
        if (sessionExpired(failure)) {
          void logout();
          return;
        }
        setHistoryResponse({
          account,
          attempt: historyRetry,
          error: requestMessage(failure),
        });
      },
    );
    return () => request.abort();
  }, [history, account, loadedHistory, historyRetry, logout]);

  async function loadBilling(accountNumber, signal) {
    setBilling({ loading: true });
    try {
      const data = await getOverview(
        {
          account_number: accountNumber,
          section: "billing",
          period_months: 12,
        },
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
      setError(requestMessage(failure));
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
      setError("Enter a billing account number.");
      return;
    }
    void lookup({
      account_number: identifier.trim(),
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
            <label className="desk-search-field">
              Billing account number
              <span>
                <Search size={18} />
                <input
                  value={identifier}
                  onChange={(event) => setIdentifier(event.target.value)}
                  placeholder="Enter the billing account number"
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
        {!history && result && (
          <FinancialSummary
            result={result}
            billing={billing}
            retryBilling={() =>
              loadBilling(account, currentSearch.current.signal)
            }
          />
        )}
        {!history && !result && !pending && !error && (
          <section className="desk-card desk-empty">
            <span>
              <FileSearch size={30} />
            </span>
            <h2>Find a customer account</h2>
            <p>
              Enter a billing account number to see the account’s credit score,
              credit rank, and billing indicators.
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
            <FinancialHistory result={loadedHistory?.data ?? result} />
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
