import base64
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_name: str = "TelcoCrib"
    app_env: Literal["development", "test", "production"] = "development"
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8000, ge=1, le=65535)
    aws_region: str = "eu-north-1"
    aws_profile: str = ""
    s3_bucket_name: str = "slt-telcocrib-backend-data"
    s3_auth_object_key: str = "authontication/authentication.csv"
    data_cache_dir: Path = Path(".auth-cache")
    cache_refresh_interval_seconds: int = Field(default=60, ge=1)
    cache_max_staleness_seconds: int = Field(default=300, ge=1)
    auth_data_source: Literal["s3", "local"] = "s3"
    allow_legacy_s3_passwords: bool = False
    local_auth_csv_path: Path | None = None
    jwt_secret_key: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_access_token_expire_minutes: int = Field(default=15, ge=1, le=60)
    jwt_issuer: str = Field(default="telcocrib", min_length=1)
    jwt_audience: str = Field(default="telcocrib-api", min_length=1)
    cors_allowed_origins: list[str] = ["http://localhost:5173"]
    log_level: Literal["INFO", "WARNING", "ERROR"] = "INFO"
    financial_data_source: Literal["disabled", "s3", "s3_direct", "synthetic", "duckdb_local"] = "disabled"
    financial_lookup_access: Literal["bank_entitlements", "authenticated"] = "bank_entitlements"
    financial_synthetic_dir: Path = Path("local-data/synthetic-financial")
    financial_duckdb_path: Path = Field(
        default=Path("local-data/telcocrib.duckdb"),
        validation_alias=AliasChoices("financial_duckdb_path", "duckdb_snapshot_path"),
    )
    financial_entitlements_file: Path | None = None
    financial_entitlements_json: dict[str, list[str]] = Field(default_factory=dict, repr=False)
    s3_billing_prefix: str = "Billing data/"
    s3_credit_prefix: str = "Credit_Details/"
    s3_customer_insights_key: str = "customer-insights/customer_insights.csv"
    billing_cache_refresh_interval_seconds: int = Field(default=900, ge=1)
    credit_cache_refresh_interval_seconds: int = Field(default=900, ge=1)
    financial_cache_max_staleness_seconds: int = Field(default=7200, ge=1)
    financial_cache_dir: Path = Path("local-data/financial-cache")
    duckdb_memory_limit: str = "512MB"
    duckdb_temp_dir: Path | None = None
    duckdb_extension_directory: Path | None = None
    default_analysis_period_months: Literal[6, 12, 60] = 6
    billing_date_format: str = "%m/%d/%Y"
    billing_due_date_format: str = "%m/%d/%Y"
    financial_billing_grain: Literal["unverified", "account_month_repeated", "product_month"] = "unverified"
    financial_billing_account_link_verified: bool = False
    financial_cr_lookup_verified: bool = False
    financial_product_lookup_verified: bool = False

    @field_validator("financial_data_source", mode="before")
    @classmethod
    def snapshot_source(cls, value):
        return "duckdb_local" if value == "duckdb_snapshot" else value

    @field_validator(
        "local_auth_csv_path", "financial_entitlements_file", "duckdb_temp_dir", "financial_duckdb_path",
        "duckdb_extension_directory", mode="before",
    )
    @classmethod
    def blank_path(cls, value):
        return None if value == "" else value

    @field_validator("jwt_secret_key")
    @classmethod
    def strong_signing_key(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", secret):
            raise ValueError("Generate JWT_SECRET_KEY with secrets.token_urlsafe(32).")
        try:
            raw = base64.urlsafe_b64decode(secret + "=" * (-len(secret) % 4))
        except ValueError:
            raw = b""
        if len(raw) < 32 or len(set(raw)) < 16:
            raise ValueError("Generate JWT_SECRET_KEY with secrets.token_urlsafe(32).")
        return value

    @field_validator("cors_allowed_origins")
    @classmethod
    def explicit_origins(cls, values: list[str]) -> list[str]:
        for value in values:
            origin = urlsplit(value)
            if (origin.scheme not in {"http", "https"} or not origin.hostname or
                origin.username is not None or origin.path or origin.query or origin.fragment or
                "*" in value or any(char.isspace() for char in value)):
                raise ValueError("Use explicit HTTP or HTTPS origins with no trailing slash.")
            _ = origin.port
        return values

    @model_validator(mode="after")
    def check_deployment(self):
        if self.financial_lookup_access == "authenticated" and (
            self.app_env not in {"development", "test"}
            or self.app_host not in {"127.0.0.1", "::1", "localhost"}
            or self.financial_data_source not in {"s3_direct", "duckdb_local"}
            or (self.app_env == "development" and self.auth_data_source != "s3")
        ):
            raise ValueError("Authenticated lookup access requires loopback-only direct-S3 or DuckDB development or test mode.")
        if self.financial_data_source == "synthetic" and (
            self.app_env == "production" or self.app_host not in {"127.0.0.1", "::1", "localhost"}
        ):
            raise ValueError("Synthetic financial data requires a loopback non-production environment.")
        if self.financial_cache_max_staleness_seconds <= max(
            self.billing_cache_refresh_interval_seconds, self.credit_cache_refresh_interval_seconds
        ):
            raise ValueError("Financial staleness must exceed both refresh intervals.")
        if self.financial_entitlements_file and self.financial_entitlements_json:
            raise ValueError("Configure only one financial entitlement source.")
        if self.financial_data_source in {"s3", "synthetic"}:
            financial = self.financial_cache_dir.resolve()
            authentication = self.data_cache_dir.resolve()
            if financial.is_relative_to(authentication) or authentication.is_relative_to(financial):
                raise ValueError("Financial and authentication cache locations must be separate.")
            if self.duckdb_temp_dir:
                spill = self.duckdb_temp_dir.resolve()
                if spill.is_relative_to(authentication) or authentication.is_relative_to(spill):
                    raise ValueError("Financial spill and authentication cache locations must be separate.")
        if self.cache_max_staleness_seconds < self.cache_refresh_interval_seconds:
            raise ValueError("Maximum cache staleness must be at least the refresh interval.")
        if self.auth_data_source == "local" and (
            self.app_env == "production" or self.local_auth_csv_path is None
        ):
            raise ValueError("Local mode requires a CSV path and a non-production environment.")
        if self.allow_legacy_s3_passwords and (
            self.app_env != "development"
            or self.auth_data_source != "s3"
            or self.app_host not in {"127.0.0.1", "::1", "localhost"}
        ):
            raise ValueError("Legacy S3 passwords require loopback-only development mode.")
        if self.app_env == "production" and (
            self.aws_profile or any(not origin.startswith("https://") for origin in self.cors_allowed_origins)
        ):
            raise ValueError("Production requires the default AWS credential chain and HTTPS origins.")
        return self
