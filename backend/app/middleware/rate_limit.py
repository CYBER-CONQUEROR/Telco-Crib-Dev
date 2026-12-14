from threading import Lock
from time import monotonic

from app.core.exceptions import LoginLimited

WINDOW_SECONDS = 60


class LoginRateLimiter:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.lock = Lock()
        self.window = -1
        self.counts: dict[tuple[str, str], int] = {}

    def check(self, client: str, email: str):
        with self.lock:
            window = int(self.clock() // WINDOW_SECONDS)
            if window != self.window:
                self.window = window
                self.counts.clear()
            client_key, account_key = ("client", client), ("account", email)
            client_count = self.counts.get(client_key, 0)
            account_count = self.counts.get(account_key, 0)
            if client_count >= 30 or account_count >= 8:
                raise LoginLimited
            new_entries = int(client_count == 0) + int(account_count == 0)
            if len(self.counts) + new_entries > 20_000:
                raise LoginLimited
            self.counts[client_key] = client_count + 1
            self.counts[account_key] = account_count + 1
