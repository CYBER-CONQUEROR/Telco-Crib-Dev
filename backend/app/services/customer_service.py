import json
import math
from contextlib import contextmanager
from decimal import Decimal, localcontext
from threading import BoundedSemaphore

import duckdb

from app.core.exceptions import LoginLimited
from app.core.logging import event
from app.middleware.rate_limit import LoginRateLimiter
from app.repositories.customer_repository import CustomerRepository
from app.schemas.customer import AccountChoice, Coverage, CustomerOverview, FinancialErrorResponse, HistoricalMonth, SearchResponse
from app.schemas.data_availability import DataAvailability, DatasetStatus
from app.schemas.financial_metrics import CreditScore, CreditValue, PrimaryMetrics, SecondaryMetrics
from app.services.analytics_service import account_months, bill_level_metrics, billing_volatility, calendar_window, payment_reliability
from app.services.dataset_validation_service import connection
from app.services.direct_s3 import direct_connection


class FinancialRequestError(Exception):
    def __init__(self, status: int, code: str, detail: str, accounts=()):
        self.status = status
        self.body = FinancialErrorResponse(code=code, detail=detail, accounts=list(accounts))


class CustomerService:
    def __init__(self, settings, sync=None, startup_error=None):
        self.settings = settings
        self.sync = sync
        self.startup_error = startup_error
        self.limiter = LoginRateLimiter()
        self.query_slots = BoundedSemaphore(4)
        self.synthetic = settings.financial_data_source == "synthetic"
        self.direct = settings.financial_data_source == "s3_direct"
        self.local = settings.financial_data_source == "duckdb_local"
        self.billing_verified = self.synthetic or self.local or settings.financial_billing_account_link_verified
        self.cr_verified = self.synthetic or self.local or settings.financial_cr_lookup_verified
        self.product_verified = self.synthetic or self.local or settings.financial_product_lookup_verified
        self.grain = "account_month_repeated" if self.synthetic else ("bill_cycle" if self.direct or self.local else settings.financial_billing_grain)

    def _entitlements(self, bank_id: str) -> tuple[str, ...]:
        path = self.settings.financial_entitlements_file
        configured = self.settings.financial_entitlements_json
        if self.synthetic and path is None and not configured:
            return ("000123", "000124") if bank_id == "001" else ()
        try:
            if path is not None:
                with path.open("rb") as stream:
                    payload = stream.read(1024 * 1024 + 1)
                if len(payload) > 1024 * 1024:
                    return ()
                configured = json.loads(payload)
            values = configured.get(bank_id, [])
            if isinstance(values, list) and all(
                isinstance(value, str) and 0 < len(value) <= 128 and value.isprintable()
                and value == value.strip() for value in values
            ):
                return tuple(dict.fromkeys(values))
        except (ValueError, AttributeError, OSError):
            event("financial_entitlements_unavailable", warning=True)
        return ()

    def _authorize(self, bank_id: str, client: str) -> tuple[str, ...] | None:
        try:
            self.limiter.check(client, bank_id)
        except LoginLimited:
            raise FinancialRequestError(429, "lookup_rate_limited", "Too many financial lookups.") from None
        if self.settings.financial_lookup_access == "authenticated":
            return None
        accounts = self._entitlements(bank_id)
        if not accounts:
            raise FinancialRequestError(403, "financial_access_denied", "This bank has no configured lookup access.")
        return accounts

    def _availability(self, snapshots, errors):
        def status(kind):
            snapshot = snapshots.get(kind)
            periods = sorted({
                month for item in snapshot.objects
                for month in (item.months if kind == "billing" else (item.period,))
                if month
            }) if snapshot else []
            return DatasetStatus(
                data_status=self.sync.freshness(snapshot) if self.sync else "unavailable",
                snapshot_time=snapshot.confirmed_at.isoformat() if snapshot else None,
                periods=periods, last_refresh_error=errors.get(kind) or self.startup_error,
            )

        billing, ba = status("billing"), status("BA")
        return DataAvailability(
            ready="available" in {billing.data_status, ba.data_status},
            billing=billing, credit_ba=ba, credit_cr=status("CR"), customer_insights=status("insights"),
            billing_grain=self.grain, billing_account_link_verified=self.billing_verified,
            cr_lookup_verified=self.cr_verified, product_lookup_verified=self.product_verified,
        )

    def _snapshot(self):
        snapshots, errors = self.sync.view() if self.sync else ({}, {})
        return snapshots, self._availability(snapshots, errors)

    def availability(self):
        return self._snapshot()[1]

    def _query_state(self):
        snapshots, availability = self._snapshot()
        if not availability.ready:
            stale = "stale" in {availability.billing.data_status, availability.credit_ba.data_status}
            raise FinancialRequestError(
                503, "financial_cache_stale" if stale else "financial_data_unavailable",
                "No current financial snapshot is available.",
            )
        billing = snapshots["billing"].objects if availability.billing.data_status == "available" else ()
        credit = snapshots["BA"].objects if availability.credit_ba.data_status == "available" else ()
        return availability, billing, credit

    @contextmanager
    def _connection(self):
        if not self.query_slots.acquire(blocking=False):
            raise FinancialRequestError(503, "financial_query_busy", "Financial lookups are temporarily busy.")
        try:
            if self.local:
                session = duckdb.connect(str(self.settings.financial_duckdb_path), read_only=True, config={
                    "threads": "4", "memory_limit": self.settings.duckdb_memory_limit,
                    "preserve_insertion_order": "false",
                })
            else:
                session = direct_connection(self.settings) if self.direct else connection(self.settings, self.sync.spill)
            with session as db:
                yield db
        finally:
            self.query_slots.release()

    def _resolve(self, repo, identifier_type, identifier, allowed, as_of=None):
        if identifier_type == "account_number":
            can_lookup = allowed is None or identifier in allowed
            accounts = [identifier] if can_lookup and repo.account_exists(identifier) else []
            if self.direct and not accounts and can_lookup and not (repo.billing and repo.credit):
                raise FinancialRequestError(503, "financial_data_unavailable", "Account coverage could not be confirmed.")
        elif identifier_type == "cr_number":
            if not self.cr_verified:
                raise FinancialRequestError(422, "cr_mapping_unverified", "CR-number lookup has not been verified.")
            if not repo.credit:
                raise FinancialRequestError(503, "credit_mapping_unavailable", "The CR-to-account mapping is unavailable.")
            accounts = repo.resolve_cr(identifier, allowed, as_of)
        else:
            if not self.product_verified:
                raise FinancialRequestError(422, "product_mapping_unverified", "Product lookup has not been verified.")
            if not repo.billing:
                raise FinancialRequestError(503, "product_mapping_unavailable", "The product-to-account mapping is unavailable.")
            accounts = repo.resolve_product(identifier, allowed, as_of)
        if not accounts:
            raise FinancialRequestError(404, "account_not_found", "No accessible account matches that identifier.")
        if len(accounts) > 50:
            raise FinancialRequestError(409, "too_many_account_matches", "Use an exact account number.")
        return [AccountChoice(account_number=number, cr_number=identifier if identifier_type == "cr_number" else None)
                for number in accounts]

    def search(self, bank, client, payload):
        allowed = self._authorize(bank, client)
        _, billing, credit = self._query_state()
        try:
            with self._connection() as db:
                matches = self._resolve(CustomerRepository(db, billing, credit, self.settings if self.direct else None, local_duckdb=self.local),
                                        payload.identifier_type, payload.identifier, allowed)
        except duckdb.Error:
            raise FinancialRequestError(503, "financial_query_unavailable", "Financial data could not be queried.") from None
        event("financial_search_authorized")
        return SearchResponse(accounts=matches)

    @staticmethod
    def _credit(item, records, status):
        if not records:
            args = dict(data_status="stale" if status == "stale" else "unavailable",
                        reason="credit_cache_stale" if status == "stale" else "credit_record_missing")
            return PrimaryMetrics(credit_score=CreditScore(**args), credit_rank=CreditValue(**args))
        context = {"source": item.source.key, "as_of_month": item.period}
        if len(records) != 1:
            args = dict(**context, data_status="invalid_data", reason="conflicting_credit_records",
                        warnings=["Multiple distinct BA records exist for this account and snapshot."])
            return PrimaryMetrics(credit_score=CreditScore(**args), credit_rank=CreditValue(**args))
        score, rank, _ = records[0]

        def metric(value, model):
            if value is None or value == "":
                return model(**context, data_status="unavailable", reason="credit_value_missing")
            if (isinstance(value, float) and not math.isfinite(value)) or (
                isinstance(value, Decimal) and not value.is_finite()
            ):
                return model(**context, data_status="invalid_data", reason="credit_value_nonfinite")
            return model(**context, value=value, data_status="available")

        return PrimaryMetrics(credit_score=metric(score, CreditScore), credit_rank=metric(rank, CreditValue))

    def overview(self, bank, client, payload):
        allowed = self._authorize(bank, client)
        status, billing, credit = self._query_state()
        months = payload.period_months or self.settings.default_analysis_period_months
        validated_months = status.billing.periods if billing else []
        cutoff = payload.as_of_month or max(validated_months, default=None)
        expected = calendar_window(cutoff, months) if cutoff and cutoff >= "0002-01" else ()
        history_end = payload.as_of_month or max(
            [period for period in [cutoff, *(item.period for item in credit)] if period], default=None,
        )
        history_months = (
            calendar_window(history_end, months)
            if payload.include_history and history_end and history_end >= "0002-01" else ()
        )
        credit_history = {}
        blocked = None
        if payload.section == "credit":
            blocked = "billing_not_requested"
        elif status.billing.data_status != "available":
            blocked = "billing_cache_stale" if status.billing.data_status == "stale" else "billing_snapshot_unavailable"
        elif not self.billing_verified:
            blocked = "billing_account_link_unverified"
        elif self.grain == "unverified":
            blocked = "billing_grain_unverified"
        try:
            with self._connection() as db:
                repo = CustomerRepository(db, billing, credit, self.settings if self.direct else None, local_duckdb=self.local)
                identifier = payload.identifier or payload.account_number
                credit_cutoff = payload.as_of_month if payload.as_of_month else (None if self.local else cutoff)
                item, records = None, []
                if payload.identifier_type == "account_number" and (allowed is None or identifier in allowed):
                    if payload.section == "credit":
                        item, records = repo.credit_record(identifier, credit_cutoff)
                    if payload.section == "billing" or records:
                        account = AccountChoice(account_number=identifier)
                    else:
                        account = self._overview_account(repo, payload, identifier, allowed, cutoff)
                else:
                    account = self._overview_account(repo, payload, identifier, allowed, cutoff)
                if payload.section != "billing" and not records:
                    item, records = repo.credit_record(account.account_number, credit_cutoff)
                if self.cr_verified and len(records) == 1 and records[0][2]:
                    account.cr_number = records[0][2]
                one_year = calendar_window(cutoff, 12) if cutoff else ()
                five_year = calendar_window(cutoff, 60) if cutoff else ()
                billing_window = tuple(sorted(set(expected) | set(history_months) | set(one_year) | set(five_year)))
                rows = repo.billing_rows(account.account_number, billing_window) if billing_window and not blocked else []
                for snapshot in credit:
                    if snapshot.period in history_months:
                        history_repo = CustomerRepository(db, (), (snapshot,), local_duckdb=self.local)
                        _, entries = history_repo.credit_record(account.account_number, snapshot.period)
                        if entries:
                            credit_history[snapshot.period] = self._credit(snapshot, entries, status.credit_ba.data_status)
        except duckdb.Error:
            raise FinancialRequestError(503, "financial_query_unavailable", "Financial data could not be queried.") from None
        if len(rows) > 25000:
            blocked = "account_billing_volume_exceeds_limit"
            rows = []
        with localcontext() as context:
            context.prec = 60
            if (self.direct or self.local) and rows:
                history_billings, _, _ = bill_level_metrics(rows, billing_window)
                _, otpr_1y, apd_1y = bill_level_metrics(rows, one_year)
                _, otpr_5y, apd_5y = bill_level_metrics(rows, five_year)
                ambiguous_months = []
            else:
                history_billings, ambiguous_months = account_months(rows, self.grain)
                otpr_1y = apd_1y = otpr_5y = apd_5y = None
        billings = {month: history_billings[month] for month in expected if month in history_billings}
        ambiguous = [month for month in ambiguous_months if month in expected]
        pri, cv = payment_reliability(billings, expected), billing_volatility(billings, expected)
        def period_metrics(window, otpr, apd):
            values = {month: history_billings[month] for month in window if month in history_billings}
            period_pri = payment_reliability(values, window)
            period_cv = billing_volatility(values, window)
            if otpr is None:
                from app.schemas.financial_metrics import OnTimePaymentRatio, AveragePaymentDelay
                base = dict(period_start=window[0] if window else None, period_end=window[-1] if window else None,
                            expected_months=len(window), missing_months=[])
                otpr = OnTimePaymentRatio(**base, data_status="unavailable", reason="bill_level_parquet_required")
                apd = AveragePaymentDelay(**base, data_status="unavailable", reason="bill_level_parquet_required")
            return SecondaryMetrics(payment_reliability_indicator=period_pri, billing_volatility=period_cv,
                                    on_time_payment_ratio=otpr, average_payment_delay=apd)
        insights = {"1_year": period_metrics(one_year, otpr_1y, apd_1y),
                    "5_year": period_metrics(five_year, otpr_5y, apd_5y)}
        selected = insights["1_year"] if months == 12 else insights["5_year"] if months == 60 else None
        if selected is not None:
            pri, cv = selected.payment_reliability_indicator, selected.billing_volatility
        otpr = selected.on_time_payment_ratio if selected else None
        apd = selected.average_payment_delay if selected else None
        warnings = []
        if blocked:
            warnings.append(blocked)
            all_period_metrics = [pri, cv, otpr, apd]
            for period_result in insights.values():
                all_period_metrics.extend([period_result.payment_reliability_indicator,
                                           period_result.billing_volatility,
                                           period_result.on_time_payment_ratio,
                                           period_result.average_payment_delay])
            for metric in all_period_metrics:
                if metric is None:
                    continue
                metric.data_status = "stale" if blocked == "billing_cache_stale" else "unavailable"
                metric.reason = blocked
                if payload.section != "credit":
                    metric.warnings = ["Billing calculation is unavailable for this snapshot."]
        if ambiguous:
            warnings.append("ambiguous_billing_months")
            pri.data_status, pri.reason = "invalid_data", "ambiguous_billing_grain"
            if cv.billing_volatility_percentage is None:
                cv.data_status, cv.reason = "invalid_data", "ambiguous_billing_grain"
            for metric in (pri, cv):
                metric.warnings.append("Excluded ambiguous billing months: " + ", ".join(ambiguous))
        primary = self._credit(item, records, status.credit_ba.data_status)
        if len(records) > 1:
            warnings.append("conflicting_credit_records")
        event("financial_overview_authorized")
        history = None
        if payload.include_history:
            history = []
            for month in history_months:
                billing_month = history_billings.get(month)
                history.append(HistoricalMonth(
                    month=month, credit=credit_history.get(month),
                    invoice=billing_month.invoice if billing_month else None,
                    payments=billing_month.payments if billing_month else None,
                    opening_balance=billing_month.opening if billing_month else None,
                    outstanding_balance=billing_month.outstanding if billing_month else None,
                ))
        return CustomerOverview(
            customer=account, primary_metrics=primary,
            history=history,
            secondary_metrics=SecondaryMetrics(payment_reliability_indicator=pri, billing_volatility=cv,
                                               on_time_payment_ratio=otpr, average_payment_delay=apd),
            insights=insights,
            coverage=Coverage(
                requested_period_months=months, requested_as_of_month=payload.as_of_month,
                billing_as_of_month=cutoff, credit_snapshot_month=item.period if item else None,
                available_billing_months=sorted(billings),
                missing_billing_months=[month for month in expected if month not in billings],
                billing_cache=status.billing, credit_cache=status.credit_ba, warnings=warnings,
            ),
        )

    def _overview_account(self, repo, payload, identifier, allowed, cutoff):
        lookup_month = payload.as_of_month if allowed is None else cutoff
        matches = self._resolve(repo, payload.identifier_type, identifier, allowed, lookup_month)
        if len(matches) != 1:
            raise FinancialRequestError(409, "ambiguous_account", "Select an account number.", matches)
        return matches[0]
