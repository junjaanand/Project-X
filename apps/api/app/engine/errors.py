"""Typed domain error exceptions for lifecycle hooks and inventory rules."""

from typing import Any


class DomainError(Exception):
    """Business rule or hook veto raised inside an order/inventory transaction."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 422,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
