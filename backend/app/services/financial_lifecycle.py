import asyncio
from time import monotonic

import duckdb

from app.core.logging import event
from app.services.customer_service import CustomerService
from app.services.dataset_sync_service import DatasetSync, KINDS
from app.services.direct_s3 import DirectDatasetIndex
from app.services.local_duckdb_snapshot import LocalDuckDBSnapshot
from app.services.financial_source import S3FinancialSource, SyntheticFinancialSource


def create_financial_service(settings):
    if settings.financial_data_source == "disabled":
        return CustomerService(settings, startup_error="financial_sync_disabled")
    if settings.financial_data_source == "s3_direct":
        return CustomerService(settings, DirectDatasetIndex(settings, S3FinancialSource(settings)))
    if settings.financial_data_source == "duckdb_snapshot":
        try:
            return CustomerService(settings, LocalDuckDBSnapshot(settings))
        except (OSError, ValueError, duckdb.Error):
            event("financial_duckdb_snapshot_invalid", warning=True)
            return CustomerService(settings, startup_error="financial_duckdb_snapshot_invalid")
    source = (
        S3FinancialSource(settings) if settings.financial_data_source == "s3"
        else SyntheticFinancialSource(settings.financial_synthetic_dir)
    )
    try:
        sync = DatasetSync(settings, source)
    except OSError:
        event("financial_cache_initialization_failed", warning=True)
        return CustomerService(settings, startup_error="financial_cache_initialization_failed")
    return CustomerService(settings, sync)


async def maintain_financial_data(service: CustomerService, stopping: asyncio.Event):
    if service.sync is None or service.local_snapshot:
        return
    kinds = ("BA", "CR", "insights", "billing") if service.direct else KINDS
    intervals = {
        kind: (service.settings.billing_cache_refresh_interval_seconds if kind == "billing"
               else service.settings.credit_cache_refresh_interval_seconds)
        for kind in kinds
    }
    deadlines = dict.fromkeys(kinds, 0.0)
    while not stopping.is_set():
        for kind in kinds:
            if stopping.is_set():
                return
            if monotonic() >= deadlines[kind]:
                try:
                    await asyncio.to_thread(service.sync.refresh, kind)
                except Exception:
                    service.sync._failure(kind, "financial_refresh_failed")
                deadlines[kind] = monotonic() + intervals[kind]
        try:
            await asyncio.wait_for(stopping.wait(), timeout=max(0, min(deadlines.values()) - monotonic()))
        except TimeoutError:
            pass
