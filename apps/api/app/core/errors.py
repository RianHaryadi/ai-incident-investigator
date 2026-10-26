"""API error type shared by endpoints and exception handlers."""


class ApiError(Exception):
    """An error that maps directly onto the blueprint error envelope."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
