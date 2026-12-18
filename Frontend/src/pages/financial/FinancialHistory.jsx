import { useId, useState } from "react";
import { ArrowLeft, CalendarDays } from "lucide-react";
import { Link } from "react-router-dom";
import { formatMoney, formatMonth, formatValue } from "./financialFormat";

const compactNumber = new Intl.NumberFormat("en", {
  notation: "compact",
  maximumFractionDigits: 1,
});
const rankOrder = new Intl.Collator("en", { numeric: true });
const periods = [3, 6, 12, 24, 36, 60];
const plotWidth = 480;
const plotHeight = 160;
const top = 8;
const bottom = 152;

const creditCharts = [
  {
    title: "Credit score",
    description: "Recorded account scores",
    fields: [
      { label: "Credit score", read: (row) => row.credit?.credit_score?.value },
    ],
  },
  {
    title: "Credit rank",
    description: "Recorded rank categories",
    categorical: true,
    fields: [
      { label: "Credit rank", read: (row) => row.credit?.credit_rank?.value },
    ],
  },
];

const billingCharts = [
  {
    title: "Invoices and payments",
    description: "Monthly amounts in LKR",
    type: "bars",
    format: formatMoney,
    fields: [
      { label: "Net invoice", read: (row) => row.invoice },
      { label: "Recorded payments", read: (row) => row.payments },
    ],
  },
  {
    title: "Outstanding balance",
    description: "Opening and closing balances in LKR",
    format: formatMoney,
    startAtZero: true,
    fields: [
      { label: "Outstanding balance", read: (row) => row.outstanding_balance },
      { label: "Balance brought forward", read: (row) => row.opening_balance },
    ],
  },
];

const indicatorCharts = [
  [
    "Payment reliability",
    "Recorded payments as a share of obligations",
    "payment_reliability",
    "%",
  ],
  [
    "Billing volatility",
    "Variation in net monthly invoices",
    "billing_volatility",
    "%",
  ],
  [
    "On-time payment ratio",
    "Eligible bills settled by their due date",
    "on_time_payment_ratio",
    "%",
  ],
  [
    "Average payment delay",
    "Negative values indicate early payments",
    "average_payment_delay",
    " days",
  ],
].map(([title, description, key, unit]) => ({
  title,
  description,
  format: (value) => (value == null ? "—" : formatValue(value) + unit),
  fields: [
    {
      label: title,
      read: (row) => row.billing_indicators?.[key]?.value,
      partial: (row) =>
        row.billing_indicators?.[key]?.data_status === "partial",
    },
  ],
}));

function monthIndex(month) {
  const [year, number] = month.split("-").map(Number);
  return year * 12 + number;
}

function compactMonth(month) {
  const [name, year] = formatMonth(month).split(" ");
  return name + " ’" + year.slice(-2);
}

function monthTicks(count) {
  const segments = Math.min(4, count - 1);
  return segments < 1
    ? [0]
    : Array.from({ length: segments + 1 }, (_, i) =>
        Math.round((i * (count - 1)) / segments),
      );
}

function ChartPlot({ rows, chart }) {
  const [selected, setSelected] = useState(null);
  const {
    title,
    fields,
    format = formatValue,
    categorical,
    startAtZero,
    type,
  } = chart;
  const data = rows.map((row) => fields.map((field) => field.read(row)));
  const categories = categorical
    ? [
        ...new Set(
          data
            .flat()
            .filter((value) => value != null)
            .map(String),
        ),
      ].sort(rankOrder.compare)
    : null;
  const positions = data.map((values) =>
    values.map((value) => {
      if (value == null) return null;
      if (categories) return categories.indexOf(String(value));
      return Number.isFinite(value) ? value : null;
    }),
  );
  const observed = positions.flat().filter((value) => value != null);
  if (!observed.length)
    return (
      <div className="desk-chart-empty">No recorded values in this period.</div>
    );

  const bars = type === "bars";
  const baseline = bars || startAtZero ? [0] : [];
  const min = Math.min(...observed, ...baseline);
  const max = Math.max(...observed, ...baseline);
  const low = min === max ? (bars ? 0 : min - 1) : min;
  const high = min === max ? max + 1 : max;
  const y = (value) => bottom - ((value - low) / (high - low)) * (bottom - top);
  const barPadding = plotWidth / rows.length / 2;
  const left = bars ? barPadding : 12;
  const right = plotWidth - left;
  const x = (index) =>
    rows.length === 1
      ? plotWidth / 2
      : left + (index * (right - left)) / (rows.length - 1);
  const barWidth = Math.min(20, plotWidth / rows.length / 3);
  const ticks = categories
    ? monthTicks(categories.length).map((index) => [index, categories[index]])
    : [high, low + (high - low) / 2, low].map((value) => [
        value,
        compactNumber.format(value),
      ]);
  const xPercent = (index) => (x(index) / plotWidth) * 100;

  function selectPointer(event) {
    const bounds = event.currentTarget.getBoundingClientRect();
    const relative = ((event.clientX - bounds.left) / bounds.width) * plotWidth;
    const index =
      rows.length === 1
        ? 0
        : Math.round(((relative - left) * (rows.length - 1)) / (right - left));
    setSelected(Math.max(0, Math.min(rows.length - 1, index)));
  }

  function selectKeyboard(event) {
    const current = selected ?? rows.length - 1;
    const next = {
      ArrowLeft: Math.max(0, current - 1),
      ArrowRight: Math.min(rows.length - 1, current + 1),
      Home: 0,
      End: rows.length - 1,
      Escape: null,
    };
    if (!Object.hasOwn(next, event.key)) return;
    event.preventDefault();
    setSelected(next[event.key]);
  }

  const active = selected == null ? null : rows[selected];
  return (
    <>
      <div className="desk-chart-frame">
        <div className="desk-chart-axis" aria-hidden="true">
          {ticks.map(([value, label]) => (
            <span
              key={value}
              style={{ top: (y(value) / plotHeight) * 100 + "%" }}
            >
              {label}
            </span>
          ))}
        </div>
        <div className="desk-chart-area">
          <div
            className="desk-chart-track"
            role="group"
            aria-label={
              title + " points. Use Left and Right arrows to explore months."
            }
            tabIndex={0}
            onPointerMove={selectPointer}
            onPointerDown={selectPointer}
            onPointerLeave={(event) => {
              if (event.pointerType !== "touch") setSelected(null);
            }}
            onFocus={() => setSelected((value) => value ?? rows.length - 1)}
            onBlur={() => setSelected(null)}
            onKeyDown={selectKeyboard}
          >
            <svg
              viewBox={`0 0 ${plotWidth} ${plotHeight}`}
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              {ticks.map(([value]) => (
                <line
                  key={value}
                  x1="0"
                  x2={plotWidth}
                  y1={y(value)}
                  y2={y(value)}
                  className="desk-gridline"
                />
              ))}
              {bars && (
                <line
                  x1="0"
                  x2={plotWidth}
                  y1={y(0)}
                  y2={y(0)}
                  className="desk-chart-baseline"
                />
              )}
              {active && (
                <line
                  x1={x(selected)}
                  x2={x(selected)}
                  y1={top}
                  y2={bottom}
                  className="desk-chart-crosshair"
                />
              )}
              {fields.map((field, series) => (
                <g
                  key={field.label}
                  className={`desk-chart-series desk-chart-series-${series}`}
                >
                  {positions.map((values, index) => {
                    const value = values[series];
                    if (value == null) return null;
                    const cx = x(index);
                    const cy = y(value);
                    if (bars) {
                      return (
                        <rect
                          key={rows[index].month}
                          x={cx + (series - fields.length / 2) * barWidth}
                          y={Math.min(cy, y(0))}
                          width={barWidth - 1}
                          height={Math.max(1, Math.abs(cy - y(0)))}
                          rx="1"
                          opacity={active && selected !== index ? 0.48 : 1}
                        />
                      );
                    }
                    const previous = positions[index - 1]?.[series];
                    return (
                      <g key={rows[index].month}>
                        {previous != null && (
                          <path
                            d={
                              categorical
                                ? `M ${x(index - 1)} ${y(previous)} H ${cx} V ${cy}`
                                : `M ${x(index - 1)} ${y(previous)} L ${cx} ${cy}`
                            }
                          />
                        )}
                        <circle
                          cx={cx}
                          cy={cy}
                          r={selected === index ? 4.5 : 2.6}
                        />
                      </g>
                    );
                  })}
                </g>
              ))}
            </svg>
            {active && (
              <div
                className="desk-chart-tooltip"
                role="status"
                style={{
                  "--point-x": xPercent(selected) + "%",
                }}
              >
                <strong>{formatMonth(active.month)}</strong>
                {fields.map((field, index) => (
                  <div key={field.label}>
                    <span>{field.label}</span>
                    <b>{format(data[selected][index])}</b>
                    {field.partial?.(active) && <small>Partial coverage</small>}
                  </div>
                ))}
              </div>
            )}
          </div>
          <div className="desk-chart-months" aria-hidden="true">
            {monthTicks(rows.length).map((index) => (
              <span
                key={rows[index].month}
                style={{ left: xPercent(index) + "%" }}
              >
                {compactMonth(rows[index].month)}
              </span>
            ))}
          </div>
        </div>
      </div>
      {fields.length > 1 && (
        <div className="desk-chart-legend">
          {fields.map((field, index) => (
            <span className={`desk-chart-series-${index}`} key={field.label}>
              {field.label}
            </span>
          ))}
        </div>
      )}
    </>
  );
}

function HistoryChart({ chart, rows }) {
  const titleId = useId();
  const [period, setPeriod] = useState(12);
  const hasValue = (row) =>
    chart.fields.some((field) => field.read(row) != null);
  const first = rows.findIndex(hasValue);
  const last = rows.findLastIndex(hasValue);
  const chartRows =
    first === -1
      ? []
      : rows
          .slice(first, last + 1)
          .filter(
            (row) =>
              monthIndex(row.month) > monthIndex(rows[last].month) - period,
          );
  const latest = chartRows.at(-1);
  const format = chart.format ?? formatValue;
  const latestField =
    latest && chart.fields.find((field) => field.read(latest) != null);
  return (
    <section className="desk-card desk-chart" aria-labelledby={titleId}>
      <div className="desk-chart-heading">
        <div>
          <h3 id={titleId}>{chart.title}</h3>
          <p>{chart.description}</p>
        </div>
        <select
          className="desk-chart-period"
          value={period}
          aria-label={chart.title + " date range"}
          onChange={(event) => setPeriod(Number(event.target.value))}
        >
          {periods.map((length) => (
            <option key={length} value={length}>
              {length === 60 ? "Last 5 years" : `Last ${length} months`}
            </option>
          ))}
        </select>
      </div>
      {latest && (
        <div className="desk-chart-latest">
          <strong>{format(latestField.read(latest))}</strong>
          <span>
            {chart.fields.length > 1 && `${latestField.label} · `}
            {formatMonth(latest.month)}
          </span>
        </div>
      )}
      <ChartPlot key={period} rows={chartRows} chart={chart} />
    </section>
  );
}

export default function FinancialHistory({ result }) {
  const rows = result.history;
  const recorded = rows?.filter((row) =>
    [...creditCharts, ...billingCharts].some((chart) =>
      chart.fields.some((field) => field.read(row) != null),
    ),
  );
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
        {recorded?.length > 0 && (
          <div className="desk-history-coverage">
            <CalendarDays size={16} /> {formatMonth(recorded[0].month)} –{" "}
            {formatMonth(recorded.at(-1).month)}
          </div>
        )}
      </div>
      {recorded?.length > 0 && (
        <>
          <section
            className="desk-history-section"
            aria-labelledby="history-credit"
          >
            <h2 id="history-credit">Credit snapshots</h2>
            <div className="desk-charts">
              {creditCharts.map((chart) => (
                <HistoryChart key={chart.title} chart={chart} rows={rows} />
              ))}
            </div>
          </section>
          <section
            className="desk-history-section"
            aria-labelledby="history-billing"
          >
            <h2 id="history-billing">Billing activity</h2>
            <div className="desk-charts">
              {billingCharts.map((chart) => (
                <HistoryChart key={chart.title} chart={chart} rows={rows} />
              ))}
            </div>
          </section>
          <section
            className="desk-history-section"
            aria-labelledby="history-indicators"
          >
            <div className="desk-section-heading">
              <h2 id="history-indicators">Payment behaviour</h2>
              <p>Each point uses the 12 months ending in that month.</p>
            </div>
            <div className="desk-charts">
              {indicatorCharts.map((chart) => (
                <HistoryChart key={chart.title} chart={chart} rows={rows} />
              ))}
            </div>
          </section>
        </>
      )}
      {Array.isArray(rows) && !recorded.length && (
        <p className="desk-notice" role="status">
          No historical records are available for this account.
        </p>
      )}
    </>
  );
}
