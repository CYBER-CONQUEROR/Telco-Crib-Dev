class DatasetUnavailable(Exception):
    """No usable authentication snapshot is available."""


class DatasetInvalid(Exception):
    """The source returned an invalid credential dataset."""


class SourceUnavailable(Exception):
    def __init__(self, reason: str, *, transient: bool = False):
        super().__init__(reason)
        self.transient = transient


class InvalidCredentials(Exception):
    pass


class LoginLimited(Exception):
    pass


class AuthenticationBusy(Exception):
    pass
