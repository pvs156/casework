from __future__ import annotations

ERROR_CODES = (
    "invalid_argument", "not_found", "forbidden", "conflict", "approval_required",
    "approval_expired", "precondition_changed", "rate_limited", "timeout", "unavailable",
)
RETRYABLE_CODES = frozenset({"timeout", "unavailable", "rate_limited"})


class ToolError(Exception):
    def __init__(self, code: str, message: str, request_id: str = "", retryable: bool | None = None):
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code: {code}")
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.request_id = request_id
        self.retryable = (code in RETRYABLE_CODES) if retryable is None else retryable

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
            "request_id": self.request_id,
        }
