import pytest

from app.core.security import verify_password
from app.services.cache_service import validated_records
from conftest import DEMO_PASSWORD, write_dataset
from scripts.hash_auth_csv import migrate


def test_migration_preserves_input_and_never_overwrites_output(tmp_path, rows):
    source = tmp_path / "legacy.csv"
    output = tmp_path / "prepared.csv"
    row = list(rows[0])
    row[3] = DEMO_PASSWORD
    write_dataset(source, [row])
    original = source.read_bytes()
    migrate(source, output)
    assert source.read_bytes() == original
    assert DEMO_PASSWORD.encode() not in output.read_bytes()
    assert verify_password(validated_records(output.read_bytes())[0][3], DEMO_PASSWORD)
    with pytest.raises(FileExistsError):
        migrate(source, source)
    with pytest.raises(FileExistsError):
        migrate(source, output)
