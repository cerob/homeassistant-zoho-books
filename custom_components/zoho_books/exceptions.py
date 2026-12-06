"""Exceptions raised by the Zoho Books integration."""

from __future__ import annotations


class ZohoBooksError(Exception):
    """Base exception for Zoho Books errors."""

    def __init__(self, message: str, *, code: int | str | None = None) -> None:
        """Initialize the exception."""
        super().__init__(message)
        self.code = code


class ZohoBooksAuthError(ZohoBooksError):
    """Authentication or authorization failure requiring user reauthentication."""


class ZohoBooksScopeError(ZohoBooksError):
    """Missing OAuth scope or module permission for a specific Zoho Books resource."""


class ZohoBooksRateLimitError(ZohoBooksError):
    """Rate limit or daily API quota exceeded on Zoho Books."""


class ZohoBooksConnectionError(ZohoBooksError):
    """Network, timeout, or upstream 5xx failure talking to Zoho Books."""
