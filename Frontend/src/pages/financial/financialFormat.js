const number = new Intl.NumberFormat("en", { maximumFractionDigits: 5 });
const month = new Intl.DateTimeFormat("en", {
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

export const formatValue = (value) =>
  value == null
    ? "—"
    : typeof value === "number"
      ? number.format(value)
      : value;

export const formatMonth = (value) =>
  value ? month.format(new Date(value + "-01T00:00:00Z")) : "—";

export const statusLabel = {
  available: "Available",
  partial: "Partial coverage",
  unavailable: "Unavailable",
  stale: "Stale",
  invalid_data: "Data issue",
};
