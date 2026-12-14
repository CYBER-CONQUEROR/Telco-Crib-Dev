from dataclasses import dataclass, field

import duckdb

from app.schemas.auth import UserProfile


@dataclass(frozen=True)
class Account:
    profile: UserProfile
    password_hash: str = field(repr=False)


class AuthRepository:
    def __init__(self, records: list[tuple[str, str, str, str, str]]):
        self.connection = duckdb.connect(":memory:", config={
            "threads": 1, "enable_external_access": False, "temp_directory": "",
        })
        try:
            self.connection.execute("""
                CREATE TABLE accounts (
                    bank_id VARCHAR PRIMARY KEY, bank_name VARCHAR NOT NULL,
                    email VARCHAR UNIQUE NOT NULL, password VARCHAR NOT NULL, status VARCHAR NOT NULL
                )
            """)
            self.connection.executemany("INSERT INTO accounts VALUES (?, ?, ?, ?, ?)", records)
        except duckdb.Error:
            self.connection.close()
            raise

    def by_email(self, email: str) -> Account | None:
        row = self.connection.execute(
            "SELECT bank_id, bank_name, email, status, password FROM accounts WHERE email = ?", [email]
        ).fetchone()
        return Account(UserProfile(
            bank_id=row[0], bank_name=row[1], email=row[2], status=row[3]
        ), row[4]) if row else None

    def by_bank_id(self, bank_id: str) -> UserProfile | None:
        row = self.connection.execute(
            "SELECT bank_id, bank_name, email, status FROM accounts WHERE bank_id = ?", [bank_id]
        ).fetchone()
        return UserProfile(bank_id=row[0], bank_name=row[1], email=row[2], status=row[3]) if row else None

    def close(self):
        self.connection.close()
