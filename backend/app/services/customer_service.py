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
from app.schemas.customer import (
    AccountChoice, Coverage, CustomerOverview, FinancialErrorResponse, HistoricalBillingIndicators,
    HistoricalIndicator, HistoricalMonth, SearchResponse,
)
from app.schemas.data_availability import DataAvailability, DatasetStatus
from app.schemas.financial_metrics import AveragePaymentDelay, CreditScore, CreditValue, OnTimePaymentRatio, PrimaryMetrics, SecondaryMetrics
from app.services.analytics_service import (
    account_months, bill_cycles, bill_months, billing_volatility, calendar_window, payment_reliability, payment_timing,
)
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
        self.grain = ("bill_cycle" if self.local else "account_month_repeated" if self.synthetic
                      else settings.financial_billing_grain)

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
            cr_lookup_verified=False, product_lookup_verified=False,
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
                session = self.sync.connection()
            else:
                session = direct_connection(self.settings) if self.direct else connection(self.settings, self.sync.spill)
            with session as db:
                yield db
        finally:
            self.query_slots.release()

    def _resolve(self, repo, identifier, allowed):
        if allowed is None or identifier in allowed:
            if repo.account_exists(identifier):
                return AccountChoice(account_number=identifier)
            if self.direct and not (repo.billing and repo.credit):
                raise FinancialRequestError(503, "financial_data_unavailable", "Account coverage could not be confirmed.")
        raise FinancialRequestError(404, "account_not_found", "No accessible billing account matches that number.")

    def search(self, bank, client, payload):
        allowed = self._authorize(bank, client)
        _, billing, credit = self._query_state()
        try:
            with self._connection() as db:
                repo = CustomerRepository(db, billing, credit, self.settings if self.direct else None, local_duckdb=self.local)
                match = self._resolve(repo, payload.identifier, allowed)
        except duckdb.Error:
            raise FinancialRequestError(503, "financial_query_unavailable", "Financial data could not be queried.") from None
        event("financial_search_authorized")
        return SearchResponse(accounts=[match])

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
        identifier = payload.account_number or payload.identifier
        if allowed is not None and identifier not in allowed:
            raise FinancialRequestError(404, "account_not_found", "No accessible billing account matches that number.")
        status, billing, credit = self._query_state()
        months = payload.period_months or self.settings.default_analysis_period_months
        cutoff = payload.as_of_month or max(status.billing.periods, default=None)
        expected = calendar_window(cutoff, months) if cutoff else ()
        one_year = calendar_window(cutoff, 12) if cutoff else ()
        five_year = calendar_window(cutoff, 60) if cutoff else ()
        history_end = payload.as_of_month or max(
            [period for period in [cutoff, *(item.period for item in credit)] if period], default=None,
        )
        history_months = calendar_window(history_end, months) if payload.include_history and history_end else ()
        if payload.include_history and months == 60:
            history_months = tuple(sorted(set(history_months) | set(five_year)))
        billing_window = set(five_year) | set(history_months)
        if history_months:
            billing_window.update(calendar_window(history_months[0], 12))
        window = tuple(sorted(billing_window))
        credit_history = {}
        blocked = None
        if payload.section == "credit":
            blocked = "billing_not_requested"
        elif status.billing.data_status != "available":
            blocked = "billing_cache_stale" if status.billing.data_status == "stale" else "billing_snapshot_unavailable"
        elif not self.billing_verified:
            blocked = "billing_account_link_unverified"

        try:
            with self._connection() as db:
                repo = CustomerRepository(db, billing, credit, self.settings if self.direct else None,
                                          local_duckdb=self.local)
                credit_cutoff = payload.as_of_month if payload.section == "credit" or self.local else cutoff
                item, records = None, []
                if payload.section != "billing":
                    item, records = repo.credit_record(identifier, credit_cutoff)
                    if not records:
                        self._resolve(repo, identifier, allowed)
                account = AccountChoice(account_number=identifier)
                if self.cr_verified and len(records) == 1 and records[0][2]:
                    account.cr_number = records[0][2]
                rows = repo.billing_rows(identifier, window) if window and not blocked else []
                if payload.section == "billing" and not rows:
                    self._resolve(repo, identifier, allowed)
                for snapshot in credit:
                    if snapshot.period in history_months:
                        history_repo = CustomerRepository(db, (), (snapshot,), local_duckdb=self.local)
                        _, entries = history_repo.credit_record(identifier, snapshot.period)
                        if entries:
                            credit_history[snapshot.period] = self._credit(snapshot, entries, status.credit_ba.data_status)
        except duckdb.Error:
            raise FinancialRequestError(503, "financial_query_unavailable", "Financial data could not be queried.") from None

        if len(rows) > 25000:
            blocked = "account_billing_volume_exceeds_limit"
            rows = []
        legacy_rows = [row for row in rows if len(row) == 7]
        bill_rows = [row for row in rows if len(row) == 10]
        with localcontext() as context:
            context.prec = 60
            history_billings, legacy_ambiguous = account_months(legacy_rows, self.grain)
            cycles, ambiguous = bill_cycles(bill_rows)
            monthly_bills = bill_months(cycles, ambiguous)
        ambiguous.update(legacy_ambiguous)
        ambiguous.update(history_billings.keys() & monthly_bills.keys())
        history_billings.update(monthly_bills)
        for month in ambiguous:
            history_billings.pop(month, None)

        insights = {
            key: self._billing_metrics(period, history_billings, cycles, ambiguous, blocked)
            for key, period in (("1_year", one_year), ("5_year", five_year))
        }
        selected = {12: "1_year", 60: "5_year"}.get(months)
        metrics = insights[selected] if selected else self._billing_metrics(expected, history_billings, cycles, ambiguous, blocked)
        billings = {month: history_billings[month] for month in expected if month in history_billings}
        warnings = [blocked] if blocked else []
        if ambiguous.intersection(expected):
            warnings.append("ambiguous_billing_months")
        if len(records) > 1:
            warnings.append("conflicting_credit_records")
        event("financial_overview_authorized")
        history = None
        if payload.include_history:
            history = []
            for month in history_months:
                billing_month = history_billings.get(month)
                indicators = None
                if billing_month and not blocked:
                    recent = self._billing_metrics(
                        calendar_window(month, 12), history_billings, cycles, ambiguous, blocked,
                    )
                    pri, cv = recent.payment_reliability_indicator, recent.billing_volatility
                    on_time, delay = recent.on_time_payment_ratio, recent.average_payment_delay
                    indicators = HistoricalBillingIndicators(
                        payment_reliability=HistoricalIndicator(value=pri.pri_percentage, data_status=pri.data_status),
                        billing_volatility=HistoricalIndicator(
                            value=cv.billing_volatility_percentage, data_status=cv.data_status,
                        ),
                        on_time_payment_ratio=HistoricalIndicator(value=on_time.otpr_percentage, data_status=on_time.data_status),
                        average_payment_delay=HistoricalIndicator(
                            value=delay.average_payment_delay_days, data_status=delay.data_status,
                        ),
                    )
                history.append(HistoricalMonth(
                    month=month, credit=credit_history.get(month),
                    invoice=billing_month.invoice if billing_month else None,
                    payments=billing_month.payments if billing_month else None,
                    opening_balance=billing_month.opening if billing_month else None,
                    outstanding_balance=billing_month.outstanding if billing_month else None,
                    billing_indicators=indicators,
                ))
        return CustomerOverview(
            customer=account, primary_metrics=self._credit(item, records, status.credit_ba.data_status),
            history=history, secondary_metrics=metrics, insights=insights,
            coverage=Coverage(
                requested_period_months=months, requested_as_of_month=payload.as_of_month,
                billing_as_of_month=cutoff, credit_snapshot_month=item.period if item else None,
                available_billing_months=sorted(billings),
                missing_billing_months=[month for month in expected if month not in billings],
                billing_cache=status.billing, credit_cache=status.credit_ba, warnings=warnings,
            ),
        )

    @staticmethod
    def _billing_metrics(period, billings, cycles, ambiguous, blocked):
        pri = payment_reliability(billings, period)
        cv = billing_volatility(billings, period)
        if cycles and not blocked:
            otpr, apd = payment_timing(cycles, period, ambiguous)
        else:
            unavailable = dict(period_start=period[0] if period else None,
                               period_end=period[-1] if period else None, expected_months=len(period),
                               missing_months=list(period), data_status="unavailable",
                               reason="bill_level_data_unavailable")
            otpr = OnTimePaymentRatio(**unavailable)
            apd = AveragePaymentDelay(**unavailable)
        if blocked:
            for metric in (pri, cv, otpr, apd):
                metric.data_status = "stale" if blocked == "billing_cache_stale" else "unavailable"
                metric.reason = blocked
                if blocked != "billing_not_requested":
                    metric.warnings = ["Billing calculation is unavailable for this snapshot."]
        invalid = sorted(ambiguous.intersection(period))
        if invalid:
            pri.data_status, pri.reason = "invalid_data", "ambiguous_billing_grain"
            if cv.billing_volatility_percentage is None:
                cv.data_status, cv.reason = "invalid_data", "ambiguous_billing_grain"
            for metric in (pri, cv, otpr, apd):
                metric.warnings.append("Excluded ambiguous billing months: " + ", ".join(invalid))
        return SecondaryMetrics(payment_reliability_indicator=pri, billing_volatility=cv,
                                on_time_payment_ratio=otpr, average_payment_delay=apd)
