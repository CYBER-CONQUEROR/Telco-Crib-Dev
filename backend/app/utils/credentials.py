import csv
import io

from email_validator import EmailNotValidError, validate_email

from app.core.exceptions import DatasetInvalid

SOURCE_COLUMNS = ("bank_id", "bank_name", "email", "password", "status", "client_secret")
CACHE_COLUMNS = SOURCE_COLUMNS[:-1]
DATASET_LIMIT = 4 * 1024 * 1024


def normalize_email(value: str) -> str:
    normalized = validate_email(value.strip(), check_deliverability=False, test_environment=True).normalized
    return normalized.casefold()


def read_rows(content: bytes):
    if not content or len(content) > DATASET_LIMIT or b"\x00" in content:
        raise DatasetInvalid
    try:
        reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        header = next(reader, [])
        if len(header) != len(SOURCE_COLUMNS) or set(header) != set(SOURCE_COLUMNS):
            raise DatasetInvalid
        for row in reader:
            if len(row) != len(header):
                raise DatasetInvalid
            yield dict(zip(header, row, strict=True))
    except (UnicodeError, csv.Error):
        raise DatasetInvalid from None


def account_columns(row: dict[str, str]) -> tuple[str, str, str, str]:
    bank_id, bank_name, status = (row[column].strip() for column in ("bank_id", "bank_name", "status"))
    if not (0 < len(bank_id) <= 128 and 0 < len(bank_name) <= 256 and 0 < len(status) <= 64):
        raise DatasetInvalid
    if any(not value.isprintable() for value in (bank_id, bank_name, status)):
        raise DatasetInvalid
    try:
        email = normalize_email(row["email"])
    except EmailNotValidError:
        raise DatasetInvalid from None
    return bank_id, bank_name, email, status.casefold()
