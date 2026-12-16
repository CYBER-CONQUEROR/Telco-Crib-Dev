import asyncio
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from pydantic_settings import SettingsError

from app.api.v1.router import router
from app.core.config import Settings
from app.core.exceptions import AuthenticationBusy, DatasetUnavailable, InvalidCredentials, LoginLimited
from app.core.logging import setup_logging
from app.core.security import TokenService
from app.middleware.http import SafeHTTPMiddleware
from app.middleware.rate_limit import WINDOW_SECONDS
from app.services.auth_service import AuthService
from app.services.cache_service import AuthCache
from app.services.customer_service import FinancialRequestError
from app.services.financial_lifecycle import create_financial_service, maintain_financial_data
from app.services.s3_service import LocalCsvSource, S3Source, SnapshotSource


async def refresh_until_stopped(cache: AuthCache, interval: int, stopping: asyncio.Event):
    while not stopping.is_set():
        try:
            await asyncio.wait_for(stopping.wait(), timeout=interval)
        except TimeoutError:
            await asyncio.to_thread(cache.refresh)


def create_app(settings: Settings | None = None, source: SnapshotSource | None = None) -> FastAPI:
    if settings is None:
        try:
            settings = Settings()
        except (ValidationError, SettingsError):
            raise RuntimeError("Invalid backend configuration. Review the environment settings.") from None
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        selected_source = source
        if selected_source is None:
            selected_source = (
                LocalCsvSource(settings.local_auth_csv_path)
                if settings.auth_data_source == "local" else S3Source(settings)
            )
        cache = AuthCache(
            selected_source, settings.data_cache_dir, settings.cache_max_staleness_seconds,
            allow_legacy_s3_passwords=settings.allow_legacy_s3_passwords,
            persist_to_disk=settings.financial_data_source not in {"s3_direct", "duckdb_snapshot"},
        )
        try:
            app.state.auth = AuthService(cache, TokenService(settings))
            await asyncio.to_thread(cache.refresh)
            stopping = asyncio.Event()
            updater = asyncio.create_task(refresh_until_stopped(cache, settings.cache_refresh_interval_seconds, stopping))
            app.state.customers = create_financial_service(settings)
            financial_updater = asyncio.create_task(maintain_financial_data(app.state.customers, stopping))
            try:
                yield
            finally:
                stopping.set()
                await asyncio.gather(updater, financial_updater)
        finally:
            cache.close()

    development = settings.app_env != "production"
    app = FastAPI(
        title=f"{settings.app_name} API", version="1.0.0", lifespan=lifespan,
        docs_url="/docs" if development else None,
        redoc_url=None, openapi_url="/openapi.json" if development else None,
    )
    app.add_middleware(SafeHTTPMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(router)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError):
        if _request.url.path.startswith("/api/v1/customers/"):
            return JSONResponse({"code": "invalid_customer_request", "detail": "Invalid customer lookup request."}, 422)
        return JSONResponse({"detail": "Invalid request body."}, 422)

    @app.exception_handler(FinancialRequestError)
    async def financial_error(_request: Request, error: FinancialRequestError):
        return JSONResponse(error.body.model_dump(), error.status)

    @app.exception_handler(InvalidCredentials)
    async def unauthorized(_request: Request, _error: InvalidCredentials):
        return JSONResponse({"detail": "Invalid credentials."}, 401, headers={"WWW-Authenticate": "Bearer"})

    @app.exception_handler(LoginLimited)
    async def limited(_request: Request, _error: LoginLimited):
        return JSONResponse({"detail": "Too many attempts. Try again later."}, 429,
                            headers={"Retry-After": str(WINDOW_SECONDS)})

    @app.exception_handler(AuthenticationBusy)
    @app.exception_handler(DatasetUnavailable)
    async def unavailable(_request: Request, _error: Exception):
        return JSONResponse({"detail": "Authentication is temporarily unavailable."}, 503)

    return app


def main():
    try:
        settings = Settings()
    except (ValidationError, SettingsError):
        raise SystemExit("Invalid backend configuration. Review the environment settings.") from None
    uvicorn.run(
        create_app(settings), host=settings.app_host, port=settings.app_port,
        access_log=False, server_header=False, log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
