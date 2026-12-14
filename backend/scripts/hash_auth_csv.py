import argparse
import csv
import os
from pathlib import Path

from app.core.exceptions import DatasetInvalid
from app.core.security import PASSWORD_HASHER, supported_hash
from app.services.cache_service import validated_records
from app.utils.credentials import DATASET_LIMIT, SOURCE_COLUMNS, read_rows


def write_new_csv(path: Path, rows: list[dict[str, str]]):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=SOURCE_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        with path.open("rb") as stream:
            validated_records(stream.read(DATASET_LIMIT + 1))
    except (OSError, DatasetInvalid):
        path.unlink(missing_ok=True)
        raise


def migrate(source: Path, destination: Path):
    with source.open("rb") as stream:
        rows = list(read_rows(stream.read(DATASET_LIMIT + 1)))
    for row in rows:
        password = row["password"]
        if supported_hash(password):
            continue
        if password.startswith("$") or not 1 <= len(password) <= 1024:
            raise DatasetInvalid
        row["password"] = PASSWORD_HASHER.hash(password)
    write_new_csv(destination, rows)


def main():
    parser = argparse.ArgumentParser(description="Prepare a new, Argon2id-protected authentication CSV locally.")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    try:
        migrate(options.input, options.output)
    except (DatasetInvalid, OSError):
        parser.exit(1, "Could not prepare CSV. Check its format and use a new, writable output path.\n")
    print("Validated authentication CSV written.")


if __name__ == "__main__":
    main()
