# TelcoCrib financial data dictionary

The billing CSV, latest BA and CR Parquet, and customer-insights schemas below were checked against the live S3 objects. See the [data quality report](DATA_QUALITY_REPORT.md) for the scope of verification.

| Dataset | Provided schema or role | Processing |
| --- | --- | --- |
| `Billing data/DIM_BILL_YYYY_masked.csv` | `product_serial_num`, `account_no`, `bill_dtm`, `payment_due_dtm`, `balance_fwd_amt`, `invoice_net_amt`, `outstanding_debt_amt`, `payments_amt` | CSV fields are read as strings. IDs remain strings. Explicit date formats are configured independently for billing and due dates. Amounts are nullable signed `DECIMAL(38,8)`. |
| `Credit_Details/CCW_BA_MONTH_YEAR_masked.parquet` | `cr_number`, `account_number`, `credit_score`, `credit_rank` | The account and CR columns must be string-typed. Score is a source numeric. Rank is preserved as a source string or numeric category. |
| `Credit_Details/CCW_CR_MONTH_YEAR_masked.parquet` | Latest snapshot: `cr_number`, `min_credit_score`, `max_credit_rank`. | Validated as readable nonempty Parquet for availability and profiling. The customer-level interpretation remains unverified. |
| `customer-insights/customer_insights.csv` | `account_no`, `period`, `billing_volatility_cv`, `payment_reliability_pri`. | Validated as CSV for availability and profiling. Account overview calculates indicators from the supported billing source. |

The account overview uses BA score and rank from the same applicable snapshot. Account and product IDs are never parsed as numbers. `outstanding_debt_amt` is used only as part of the source record signature for duplicate detection under the approved account-month grain. It is excluded from PRI.

## Relationship gates

- BA `account_number` → billing `account_no`: the configured lookup uses exact matches. See the report for the live overlap check. Wider production use still requires approved entitlements and review.
- BA `cr_number` → BA `account_number`: the latest live BA snapshot contains many-to-many mappings. CR lookup remains gated by `FINANCIAL_CR_LOOKUP_VERIFIED`.
- Billing `account_no` ↔ `product_serial_num`: the fixture includes multiple products per account and a product associated with multiple accounts. Production product lookup requires verification and `FINANCIAL_PRODUCT_LOOKUP_VERIFIED=true`. The API returns authorized choices when needed.

CSV IDs with leading zeros survive conversion. An identifier stored as a numeric Parquet field may have already lost leading zeros and fails BA validation.
