from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class SupplierError(Exception):
    """Any supplier failure. `user_message` is safe to show to the customer."""

    def __init__(self, message: str, user_message: str = "Supplier error, please try again later."):
        super().__init__(message)
        self.user_message = user_message


class NoNumbersAvailable(SupplierError):
    def __init__(self, message: str = "no numbers"):
        super().__init__(message, "Out of stock right now. Please try again in a few minutes.")


class CancelNotAllowed(SupplierError):
    """Supplier refused the cancel (too early, or the code was already received)."""


@dataclass
class SupplierNumber:
    order_id: str
    phone: str  # digits with country code, e.g. 919876543210


class StatusKind(StrEnum):
    WAITING = "waiting"
    CODE = "code"
    CANCELLED = "cancelled"


@dataclass
class SupplierStatus:
    kind: StatusKind
    code: str | None = None


class Supplier(Protocol):
    name: str

    @property
    def available(self) -> bool: ...

    async def get_number(self, service: str, country: str) -> SupplierNumber: ...

    async def get_status(self, order_id: str) -> SupplierStatus: ...

    async def cancel(self, order_id: str) -> None: ...

    async def finish(self, order_id: str) -> None: ...

    async def close(self) -> None: ...
