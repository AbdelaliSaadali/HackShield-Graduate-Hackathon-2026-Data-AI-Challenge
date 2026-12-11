"""Service-level errors mapped to HTTP responses by the API (codes only, no internals)."""

from __future__ import annotations


class ServiceError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, detail: str = "", code: str | None = None):
        super().__init__(detail or self.code)
        self.detail = detail[:300]
        if code:
            self.code = code


class NotFound(ServiceError):
    status, code = 404, "not_found"


class Forbidden(ServiceError):
    status, code = 403, "forbidden"


class Conflict(ServiceError):
    status, code = 409, "conflict"


class Invalid(ServiceError):
    status, code = 422, "invalid_input"
