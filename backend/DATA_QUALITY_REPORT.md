# TelcoCrib financial data quality

## Evidence and limitations

Synthetic CSV and Parquet fixtures verify repeated account-level product rows, signed values, multiple CR-account links, duplicate and conflicting BA records, score zero, and missing calendar periods. Synthetic availability includes December 2024 and January–June 2026. Live findings are listed below. Dataset-wide null and duplicate frequencies and monetary field semantics still need broader owner review.

The live check used the owner-authorized local AWS profile for read-only access. Replace the previously exposed credential. The sync writes protected local files and requires an authorized bank entitlement mapping before returning an account.

## Live S3 observations · December 14, 2026

- The listing contains five supported billing CSVs, eight BA snapshots, six CR snapshots, and one customer-insights CSV. All five billing CSV samples used ISO dates (`YYYY-MM-DD`).
- All five ISO-formatted billing CSVs converted successfully. The cache covers 57 observed months, January 2021 through December 2024 and January through September 2026. Cold billing transfer and conversion took about five minutes on the local Windows machine.
- Aggregate scans of the 2021–2024 normalized files found signed negative invoices, balances, and payments in every year. These values are preserved by the billing importer.
- The latest October BA file has 1,557,763 rows with string `account_number` and `cr_number`, numeric `credit_score`, and integral `credit_rank`. It has 1,557,763 distinct CR/account pairs, with up to 677 accounts per CR and up to two CRs per account. This supports exact account lookup and requires care for CR lookup.
- The October CR file has 1,347,592 rows. Its schema contains `cr_number`, `min_credit_score`, and `max_credit_rank`. The account overview continues to use BA values.
- The insights CSV has 1,465,672 rows and columns `account_no`, `period`, `billing_volatility_cv`, and `payment_reliability_pri`. The API computes its own billing metrics from eligible billing records.
- The September 2026 BA snapshot shared 583,076 distinct exact account IDs with the source billing data queried for the April–September window. An authorized masked account passed end-to-end S3 login and returned all four metrics. For this account, up to two products shared one identical account-month signature. The local entitlement limits the verified repeated-account-month configuration to that single account.
- S3 has no 2025 billing CSV. A separate 2025 bill-level Parquet object exists and has a different schema, including `bill_seq` and `invoice_no` and no `product_serial_num`. The current CSV pipeline excludes it pending a verified aggregation contract.

## Profiling workflow

Use the validated immutable local copies after an authorized sync. The metadata manifests map fingerprints back to S3 keys and periods. Use a protected spill directory. The profiler emits column names, DuckDB types, row and duplicate counts, nulls, candidate ID counts, within-file relationship cardinalities, billing periods, monetary signs, and counts of matching monetary signatures across products. CSV reported types describe the all-string scan. The date-format test is explicit. Inspect CR and insights independently and use pairwise BA/billing tests over representative periods.

```powershell
.\.venv\Scripts\python.exe -m scripts.profile_financial_datasets --temp-dir local-data/profile-spill <BILLING_CSV> <BA_PARQUET> <CR_PARQUET> <INSIGHTS_CSV> --overlap <BILLING_CSV> <BA_PARQUET>
```

The overlap report gives matched and unmatched distinct identifiers without outputting actual identifiers. Use multiple years and months to check whether overlap persists across time. Repeated signatures are evidence for review. They do not establish monetary grain by themselves. Record verified dates, identifiers, granularity, and monetary meanings here before enabling production metrics.

## Billing grain and failure policy

- `unverified` is the default. Both calculated metrics return an unavailable status.
- `account_month_repeated` requires verified repeated account-level values. Within an account/month, the billing datetime, due datetime and full monetary tuple must agree. The signature is counted once across repeated rows. Multiple source signatures in a month leave that month ambiguous even when amounts happen to match.
- `product_month` requires verified additive values and one product record per account/month. Equal amounts from distinct products are counted separately. A repeated or missing product identifier makes the month ambiguous. A finer-grained source with multiple true invoices per product/month needs a verified invoice key and aggregation policy.

Amounts are not replaced with zero. PRI is unavailable if the rolling calendar period has missing required records or no verified opening balance. CV uses at least two eligible invoice months and declares partial coverage. Conflicting BA records produce null credit values and a data-quality warning. The previous validated snapshot can remain available after a failed refresh until its freshness deadline.

## Measured synthetic performance

On the local Windows/Python 3.12 run, cold startup through billing and BA readiness took 255 ms. Across 30 in-process authenticated overview requests, warm latency was 30 ms median and 35 ms p95. These timings cover the synthetic source and application test client. Live S3 transfer times, production cache size, EC2 memory use, and production latency still need measurement.
