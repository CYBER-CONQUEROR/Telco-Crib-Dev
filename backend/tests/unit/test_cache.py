import os
import stat

import pytest

from app.core.exceptions import DatasetInvalid, DatasetUnavailable, SourceUnavailable
from app.services.cache_service import AuthCache, validated_records
from app.services.s3_service import LocalCsvSource
from conftest import write_dataset


@pytest.mark.parametrize("duplicate", ["email", "bank_id"])
def test_duplicate_records_are_rejected(settings, rows, duplicate):
    row = list(rows[1])
    if duplicate == "email":
        row[2] = " ANALYST@example.test "
    else:
        row[0] = rows[0][0]
    write_dataset(settings.local_auth_csv_path, [rows[0], row])
    with pytest.raises(DatasetInvalid):
        validated_records(settings.local_auth_csv_path.read_bytes())


@pytest.mark.parametrize("content", [
    b"", b"email,password\na@example.test,dummy",
    b"bank_id,bank_name,email,password,status,client_secret\n",
    b'bank_id,bank_name,email,password,status,client_secret\n"broken\n',
    b"bank_id,bank_name,email,password,status,client_secret\n001,bank\n",
])
def test_empty_missing_columns_or_malformed_csv(content):
    with pytest.raises(DatasetInvalid):
        validated_records(content)


@pytest.mark.parametrize("candidate", ["plaintext", "$argon2i$v=19$m=65536,t=3,p=4$bad$bad"])
def test_unsupported_password_formats(settings, rows, candidate):
    row = list(rows[0])
    row[3] = candidate
    write_dataset(settings.local_auth_csv_path, [row])
    with pytest.raises(DatasetInvalid):
        validated_records(settings.local_auth_csv_path.read_bytes())


def test_initialize_refresh_invalidate_and_recover(settings, rows):
    source = LocalCsvSource(settings.local_auth_csv_path)
    cache = AuthCache(source, settings.data_cache_dir, 300)
    try:
        assert not cache.ready()
        cache.refresh()
        assert cache.ready()
        assert cache.by_email("analyst@example.test").profile.bank_id == "001"
        assert cache.by_email("x' OR 1=1 --") is None
        assert cache.by_bank_id("001").bank_name == "Example Bank"
        assert b"client_secret" not in cache.path.read_bytes()
        assert b"ignored-marker" not in cache.path.read_bytes()
        if os.name == "posix":
            assert stat.S_IMODE(cache.path.stat().st_mode) == 0o600
            assert stat.S_IMODE(cache.path.parent.stat().st_mode) == 0o700
        changed = list(rows[0])
        changed[1] = "Updated Bank"
        write_dataset(settings.local_auth_csv_path, [changed])
        cache.refresh()
        assert cache.by_bank_id("001").bank_name == "Updated Bank"
        assert cache.by_bank_id("002") is None
        previous_bytes = cache.path.read_bytes()
        settings.local_auth_csv_path.write_text("broken")
        cache.refresh()
        assert not cache.ready()
        assert cache.path.read_bytes() == previous_bytes
        with pytest.raises(DatasetUnavailable):
            cache.by_bank_id("001")
        write_dataset(settings.local_auth_csv_path, rows)
        cache.refresh()
        assert cache.ready()
    finally:
        cache.close()


def test_transient_failure_only_allows_a_bounded_stale_window(settings):
    local = LocalCsvSource(settings.local_auth_csv_path)

    class Source:
        down = False

        def fetch(self, revision):
            if self.down:
                raise SourceUnavailable("test_outage", transient=True)
            return local.fetch(revision)

    now = 10
    source = Source()
    cache = AuthCache(source, settings.data_cache_dir, 10, clock=lambda: now)
    try:
        cache.refresh()
        now = 15
        cache.refresh()  # unchanged content confirms freshness
        source.down = True
        now = 24
        cache.refresh()
        assert cache.ready()
        now = 25
        assert not cache.ready()
        with pytest.raises(DatasetUnavailable):
            cache.by_email("analyst@example.test")
        source.down = False
        cache.refresh()
        assert cache.ready()
    finally:
        cache.close()
