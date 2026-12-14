import { ArrowLeft, CalendarDays } from "lucide-react";
import { Link } from "react-router-dom";
import { formatMoney, formatMonth, formatValue } from "./financialFormat";

const series = {
  score: (row) => row.credit?.credit_score?.value,
  invoice: (row) => row.invoice,
  payment: (row) => row.payments,
  outstanding: (row) => row.outstanding_balance,
};

function TrendChart({ title, unit, rows, fields, money = false, rank }) {
  const values = rows
    .flatMap((row) => fields.map((field) => series[field](row)))
    .filter(Number.isFinite);
  const min = values.length ? Math.min(...values, ...(money ? [0] : [])) : 0;
  const max = values.length ? Math.max(...values, ...(money ? [0] : [])) : 0;
  const low = min === max ? min - 1 : min;
  const high = max === min ? max + 1 : max;
  const x = (index) => 9 + index * (282 / Math.max(rows.length - 1, 1));
  const y = (value) => 112 - ((value - low) / (high - low)) * 100;

  return (
    <section className="desk-card desk-chart">
      <div className="desk-metric-heading">
        <h3>{title}</h3>
        {rank && (
          <span className="desk-status desk-status-available">
            Credit rank {formatValue(rank.value)} ·{" "}
            {formatMonth(rank.as_of_month)}
          </span>
        )}
      </div>
      <p>{unit}</p>
      {values.length ? (
        <>
          <div className="desk-chart-plot" aria-hidden="true">
            <div className="desk-chart-axis">
              <span>{formatValue(high)}</span>
              <span>{formatValue((low + high) / 2)}</span>
              <span>{formatValue(low)}</span>
            </div>
            <div className="desk-chart-area">
              <svg viewBox="0 0 300 124" preserveAspectRatio="none">
                {[12, 62, 112].map((line) => (
                  <line
                    key={line}
                    x1="0"
                    x2="300"
                    y1={line}
                    y2={line}
                    className="desk-gridline"
                  />
                ))}
                {fields.map((field) => (
                  <g key={field} className={`desk-series desk-series-${field}`}>
                    {rows.map((row, index) => {
                      const value = series[field](row);
                      if (!Number.isFinite(value)) return null;
                      const previous =
                        index > 0 ? series[field](rows[index - 1]) : null;
                      return (
                        <g key={row.month}>
                          {Number.isFinite(previous) && (
                            <line
                              x1={x(index - 1)}
                              x2={x(index)}
                              y1={y(previous)}
                              y2={y(value)}
                            />
                          )}
                          <circle cx={x(index)} cy={y(value)} r="3.5" />
                        </g>
                      );
                    })}
                  </g>
                ))}
              </svg>
              <div className="desk-chart-months">
                {rows
                  .filter(
                    (_, index) =>
                      rows.length <= 6 ||
                      index % 2 === 0 ||
                      index === rows.length - 1,
                  )
                  .map((row) => (
                    <span key={row.month}>
                      {formatMonth(row.month).split(" ")[0]}
                    </span>
                  ))}
              </div>
            </div>
          </div>
          {fields.length > 1 && (
            <div className="desk-legend">
              <span>Net invoice</span>
              <span>Recorded payments</span>
            </div>
          )}
        </>
      ) : (
        <div className="desk-chart-empty">
          No recorded values for this period.
        </div>
      )}
    </section>
  );
}

export default function FinancialHistory({
  result,
  period,
  setPeriod,
  loading,
}) {
  const rows = result.history ?? [];
  const rank = rows.findLast((row) => row.credit?.credit_rank?.value != null)
    ?.credit.credit_rank;
  return (
    <>
      <div className="desk-history-toolbar desk-card">
        <Link to="/financial-overview" className="desk-secondary">
          <ArrowLeft size={16} /> Overview
        </Link>
        <div className="desk-history-account">
          <span>Billing account</span>
          <strong>{result.customer.account_number}</strong>
        </div>
        <label className="desk-range">
          <CalendarDays size={17} />
          <span>Period</span>
          <select
            value={period}
            onChange={(event) => setPeriod(Number(event.target.value))}
            disabled={loading}
          >
            <option value={6}>Last 6 months</option>
            <option value={12}>Last 12 months</option>
          </select>
        </label>
      </div>
      {rows.length > 0 && (
        <>
          <div className="desk-charts">
            <TrendChart
              rows={rows}
              title="Credit score trend"
              unit="Recorded account snapshots"
              fields={["score"]}
              rank={rank}
            />
            <TrendChart
              rows={rows}
              title="Invoices and payments"
              unit="Monthly amounts in LKR"
              fields={["invoice", "payment"]}
              money
            />
            <TrendChart
              rows={rows}
              title="Outstanding balance"
              unit="Monthly amounts in LKR"
              fields={["outstanding"]}
              money
            />
          </div>
          <section className="desk-card desk-table-card">
            <div className="desk-table-heading">
              <h2>Monthly records</h2>
              <span>Amounts in LKR · — indicates no recorded value</span>
            </div>
            <div
              className="desk-table-scroll"
              tabIndex={0}
              role="region"
              aria-label="Monthly records table"
            >
              <table>
                <thead>
                  <tr>
                    <th scope="col">Month</th>
                    <th scope="col">Credit score</th>
                    <th scope="col">Credit rank</th>
                    <th scope="col">Net invoice</th>
                    <th scope="col">Recorded payments</th>
                    <th scope="col">Balance brought forward</th>
                    <th scope="col">Outstanding balance</th>
                  </tr>
                </thead>
                <tbody>
                  {[...rows].reverse().map((row) => (
                    <tr key={row.month}>
                      <th scope="row">{formatMonth(row.month)}</th>
                      <td>{formatValue(row.credit?.credit_score?.value)}</td>
                      <td>{formatValue(row.credit?.credit_rank?.value)}</td>
                      <td>{formatMoney(row.invoice)}</td>
                      <td>{formatMoney(row.payments)}</td>
                      <td>{formatMoney(row.opening_balance)}</td>
                      <td>{formatMoney(row.outstanding_balance)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
      {Array.isArray(result.history) && !rows.length && (
        <p className="desk-notice" role="status">
          No historical records are available for this account.
        </p>
      )}
    </>
  );
}
