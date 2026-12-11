class CentralError(Exception):
    """Base class for HPE Central client errors."""


class ReadOnlyViolationError(CentralError):
    """Raised BEFORE sending when a non-GET request (other than the OAuth2 token POST) is
    attempted against HPE Central. This must never be caught and ignored."""


class CentralAuthError(CentralError):
    """Token could not be obtained (bad credentials, SSO unreachable...)."""


class CentralAPIError(CentralError):
    def __init__(self, status_code: int, url: str, body: str = "") -> None:
        self.status_code = status_code
        self.url = url
        self.body = body[:500]
        super().__init__(f"Central API {status_code} for {url}: {self.body}")


class CentralRetryExhaustedError(CentralError):
    def __init__(self, url: str, last_status: int | None, attempts: int) -> None:
        self.url = url
        self.last_status = last_status
        self.attempts = attempts
        super().__init__(f"Gave up on {url} after {attempts} attempts (last status {last_status})")
