import csv
import os
import tempfile
from pathlib import Path
from threading import Lock
from time import monotonic

import duckdb

from app.core.exceptions import DatasetInvalid, DatasetUnavailable, SourceUnavailable
from app.core.logging import event
from app.core.security import PASSWORD_HASHER, supported_hash
from app.repositories.auth_repository import AuthRepository
from app.services.s3_service import SnapshotSource
from app.utils.credentials import CACHE_COLUMNS, account_columns, read_rows


def validated_records(
    content: bytes, *, allow_legacy_s3_passwords: bool = False
) -> list[tuple[str, str, str, str, str]]:
    rows, bank_ids, emails = [], set(), set()
    for row in read_rows(content):
        bank_id, name, email, status = account_columns(row)
        password = row["password"]
        if bank_id in bank_ids or email in emails:
            raise DatasetInvalid
        if not supported_hash(password):
            if not allow_legacy_s3_passwords or password.startswith("$") or not 1 <= len(password) <= 1024:
                raise DatasetInvalid
            password = PASSWORD_HASHER.hash(password)
        bank_ids.add(bank_id)
        emails.add(email)
        rows.append((bank_id, name, email, password, status))
    if not rows:
        raise DatasetInvalid
    return rows


class AuthCache:
    def __init__(
        self, source: SnapshotSource, root: Path, max_staleness: int, clock=monotonic,
        *, allow_legacy_s3_passwords: bool = False, persist_to_disk: bool = True,
    ):
        self.temp = None
        self.path = None
        if persist_to_disk:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.temp = tempfile.TemporaryDirectory(prefix="auth-", dir=root)
            self.path = Path(self.temp.name) / "accounts.csv"
        self.source = source
        self.max_staleness = max_staleness
        self.allow_legacy_s3_passwords = allow_legacy_s3_passwords
        self.clock = clock
        self.lock = Lock()
        self.refresh_lock = Lock()
        self.repository: AuthRepository | None = None
        self.revision: str | None = None
        self.confirmed_at: float | None = None

    def refresh(self):
        with self.refresh_lock:
            try:
                snapshot = self.source.fetch(self.revision)
                if snapshot is None:
                    with self.lock:
                        self.confirmed_at = self.clock()
                    return
                rows = validated_records(
                    snapshot.content, allow_legacy_s3_passwords=self.allow_legacy_s3_passwords
                )
                replacement = AuthRepository(rows)
                try:
                    self._persist(rows)
                except OSError:
                    replacement.close()
                    raise
                with self.lock:
                    previous = self.repository
                    self.repository = replacement
                    self.revision = snapshot.revision
                    self.confirmed_at = self.clock()
                    if previous:
                        previous.close()
                event("dataset_updated")
            except DatasetInvalid:
                self._invalidate()
                event("dataset_invalid", warning=True)
            except SourceUnavailable as error:
                if not error.transient:
                    self._invalidate()
                event(str(error), warning=True)
            except (OSError, duckdb.Error):
                self._invalidate()
                event("cache_update_failed", warning=True)

    def _persist(self, rows):
        if self.path is None:
            return
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=self.path.parent, delete=False
        ) as stream:
            pending = Path(stream.name)
            try:
                writer = csv.writer(stream)
                writer.writerow(CACHE_COLUMNS)
                writer.writerows(rows)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                os.replace(pending, self.path)
            finally:
                stream.close()
                pending.unlink(missing_ok=True)

    def _invalidate(self):
        with self.lock:
            self.confirmed_at = None
            self.revision = None

    def _fresh_repository(self) -> AuthRepository:
        if (
            self.repository is None or self.confirmed_at is None
            or self.clock() - self.confirmed_at >= self.max_staleness
        ):
            raise DatasetUnavailable
        return self.repository

    def ready(self) -> bool:
        with self.lock:
            try:
                self._fresh_repository()
            except DatasetUnavailable:
                return False
            return True

    def by_email(self, email: str):
        with self.lock:
            return self._fresh_repository().by_email(email)

    def by_bank_id(self, bank_id: str):
        with self.lock:
            return self._fresh_repository().by_bank_id(bank_id)

    def close(self):
        with self.refresh_lock, self.lock:
            if self.repository:
                self.repository.close()
            if self.temp:
                self.temp.cleanup()
