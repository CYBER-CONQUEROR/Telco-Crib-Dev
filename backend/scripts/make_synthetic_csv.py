import argparse
from pathlib import Path

from app.core.security import PASSWORD_HASHER
from app.core.exceptions import DatasetInvalid
from scripts.hash_auth_csv import write_new_csv


def main():
    parser = argparse.ArgumentParser(description="Create a local synthetic TelcoCrib account.")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    record = {
        "bank_id": "001",
        "bank_name": "Example Bank",
        "email": "analyst@example.test",
        "password": PASSWORD_HASHER.hash("TelcoCrib-demo-only-2026!"),
        "status": "active",
        "client_secret": "",
    }
    try:
        write_new_csv(args.output, [record])
    except (OSError, DatasetInvalid):
        parser.exit(1, "Could not write the synthetic CSV. Choose a new, writable output path.\n")
    print("Synthetic authentication CSV written.")


if __name__ == "__main__":
    main()
