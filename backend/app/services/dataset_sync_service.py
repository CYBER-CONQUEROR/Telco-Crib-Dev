import calendar
import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from time import monotonic

import duckdb
from botocore.exceptions import BotoCoreError, ClientError

from app.core.logging import event
from app.services.dataset_validation_service import (
    FinancialDataInvalid, connection, csv_to_billing, validate_other,
)
from app.services.financial_source import FinancialObject

MONTHS = {month.upper(): i for i, month in enumerate(calendar.month_name) if i}
BILLING = re.compile(r"DIM_BILL_([0-9]{4})_masked\.csv")
BILLING_PARQUET = re.compile(r"DIM_BILL_([0-9]{4})(?:_all)?_masked\.parquet")
CREDIT = re.compile(r"CCW_(BA|CR)_([A-Z]+)_([0-9]{4})_masked\.parquet")
KINDS = ("billing", "BA", "CR", "insights")
FORMAT_VERSION = "1"


def object_period(key: str, prefix: str, kind: str, insights_key: str, *, billing_parquet=False) -> str | None:
    if kind == "insights":
        return "" if key == insights_key else None
    if not key.startswith(prefix):
        return None
    name = key[len(prefix):]
    if kind == "billing":
        match = BILLING.fullmatch(name)
        if not match and billing_parquet:
            match = BILLING_PARQUET.fullmatch(name)
    else:
        match = CREDIT.fullmatch(name)
    if not match:
        return None
    if kind == "billing":
        return match[1] if int(match[1]) else None
    category, month, year = match.groups()
    if kind == category and month in MONTHS and int(year):
        return f"{year}-{MONTHS[month]:02d}"
    return None


def private_directory(path: Path) -> Path:
    if path.is_symlink():
        raise OSError("Private cache directory cannot be a symlink.")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        stat = path.stat()
        if stat.st_uid != os.geteuid() or stat.st_mode & 0o077:
            raise PermissionError("Financial cache paths must be owner-only.")
    return path.resolve()


@dataclass(frozen=True)
class Artifact:
    source: FinancialObject
    fingerprint: str
    path: Path | str
    period: str
    months: tuple[str, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    objects: tuple[Artifact, ...]
    confirmed_at: datetime
    confirmed_tick: float


class DatasetIndex:
    def __init__(self, settings, source, clock=monotonic):
        self.settings = settings
        self.source = source
        self.clock = clock
        self.snapshots: dict[str, Snapshot] = {}
        self.errors: dict[str, str] = {}
        # Limit conversion memory/disk use and keep manifest writes single-writer in this process.
        self.refresh_lock = Lock()
        self.state_lock = Lock()

    def prefix(self, kind: str) -> str:
        if kind == "billing":
            return self.settings.s3_billing_prefix
        if kind in {"BA", "CR"}:
            return self.settings.s3_credit_prefix
        return self.settings.s3_customer_insights_key.rpartition("/")[0] + "/"

    def view(self):
        with self.state_lock:
            return self.snapshots.copy(), self.errors.copy()

    def freshness(self, snapshot: Snapshot | None) -> str:
        if snapshot is None or not snapshot.objects:
            return "unavailable"
        if self.clock() - snapshot.confirmed_tick >= self.settings.financial_cache_max_staleness_seconds:
            return "stale"
        return "available"

    def refresh(self, kind: str):
        with self.refresh_lock:
            try:
                self._refresh(kind)
            except FinancialDataInvalid as error:
                self._failure(kind, str(error))
            except ClientError as error:
                code = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
                self._failure(kind, "financial_s3_access_denied" if code in {401, 403} else "financial_s3_unavailable")
            except BotoCoreError:
                self._failure(kind, "financial_s3_unavailable")
            except duckdb.Error:
                self._failure(kind, "financial_dataset_validation_failed")
            except OSError:
                self._failure(kind, "financial_storage_unavailable")

    def _failure(self, kind: str, reason: str):
        with self.state_lock:
            self.errors[kind] = reason
        event(reason, warning=True)


class DatasetSync(DatasetIndex):
    def __init__(self, settings, source, clock=monotonic):
        super().__init__(settings, source, clock)
        self.root = private_directory(settings.financial_cache_dir)
        self.spill = private_directory(settings.duckdb_temp_dir or self.root / "spill")
        self.directories = {name: private_directory(self.root / name) for name in (
            "raw-billing", "billing-parquet", "credit", "insights", "metadata",
        )}
        self.namespace = (
            ("s3", settings.aws_region, settings.s3_bucket_name)
            if settings.financial_data_source == "s3"
            else ("synthetic", str(settings.financial_synthetic_dir.resolve()))
        )

    def _refresh(self, kind: str):
        prefix = self.prefix(kind)
        configuration = repr((FORMAT_VERSION, self.namespace, kind, prefix,
                              self.settings.billing_date_format, self.settings.billing_due_date_format))
        manifest_file = self.directories["metadata"] / (
            hashlib.sha256(configuration.encode()).hexdigest() + ".json"
        )
        previous = self._manifest(manifest_file)
        planned = []
        for item in self.source.list(prefix):
            period = object_period(item.key, prefix, kind, self.settings.s3_customer_insights_key)
            if period is not None:
                planned.append((item, period))
        if len({period for _, period in planned}) != len(planned):
            raise FinancialDataInvalid("duplicate_dataset_period")
        artifacts = []
        for source, period in sorted(planned, key=lambda pair: pair[1]):
            fingerprint = source.fingerprint(configuration)
            artifact = previous.get(fingerprint)
            if artifact is None:
                artifact = self._materialize(kind, source, fingerprint, period)
            artifacts.append(artifact)
        stamp = datetime.now(UTC)
        self._write_manifest(manifest_file, artifacts, stamp)
        with self.state_lock:
            self.snapshots[kind] = Snapshot(tuple(artifacts), stamp, self.clock())
            self.errors.pop(kind, None)

    def _manifest(self, path: Path) -> dict[str, Artifact]:
        if not path.is_file():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            artifacts = {}
            for row in payload["objects"]:
                item = self.root / row["path"]
                if item.is_file() and item.resolve().is_relative_to(self.root):
                    artifacts[row["fingerprint"]] = Artifact(
                        FinancialObject(**row["source"]), row["fingerprint"], item,
                        row["period"], tuple(row["months"]),
                    )
            return artifacts
        except (ValueError, TypeError, KeyError):
            return {}

    def _write_manifest(self, path: Path, artifacts: list[Artifact], stamp: datetime):
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            file = Path(temp) / "manifest.json"
            with file.open("w", encoding="utf-8") as stream:
                json.dump({
                    "confirmed_at": stamp.isoformat(),
                    "objects": [
                        asdict(item) | {"path": item.path.relative_to(self.root).as_posix()}
                        for item in artifacts
                    ],
                }, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(file, path)

    def _materialize(self, kind: str, source: FinancialObject, fingerprint: str, period: str):
        data_space = shutil.disk_usage(self.root).free
        spill_space = shutil.disk_usage(self.spill).free
        reserve = 32 * 1024 * 1024
        if source.size <= 0:
            raise FinancialDataInvalid("dataset_empty")
        multiplier = 4 if kind == "billing" else 1
        if data_space < source.size * multiplier + reserve or (
            kind == "billing" and spill_space < 2 * source.size + reserve
        ):
            raise FinancialDataInvalid("financial_disk_space_low")
        group = {"billing": "billing-parquet", "BA": "credit", "CR": "credit", "insights": "insights"}[kind]
        suffix = ".csv" if kind == "insights" else ".parquet"
        destination = self.directories[group] / (fingerprint + suffix)
        months = ()
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            workspace = Path(temp)
            raw = workspace / ("object.csv" if kind in {"billing", "insights"} else "object.parquet")
            version = self.source.download(source, raw)
            with connection(self.settings, self.spill) as db:
                if kind == "billing":
                    normalized = workspace / "normalized.parquet"
                    months = csv_to_billing(db, raw, normalized, self.settings)
                else:
                    validate_other(db, raw, kind)
            if kind == "billing":
                # Close DuckDB's file handles before publishing on Windows.
                os.replace(raw, self.directories["raw-billing"] / (fingerprint + ".csv"))
                os.replace(normalized, destination)
            else:
                os.replace(raw, destination)
        recorded_source = FinancialObject(source.key, source.etag, source.size, source.modified, version)
        return Artifact(recorded_source, fingerprint, destination, period, months)
