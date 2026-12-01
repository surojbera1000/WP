import logging

from app.config import Settings
from app.suppliers.base import (
    CancelNotAllowed,
    NoNumbersAvailable,
    StatusKind,
    Supplier,
    SupplierError,
    SupplierNumber,
    SupplierStatus,
)

log = logging.getLogger(__name__)


class NoSupplier:
    """Used until a real supplier is configured. Purchases are blocked before any balance is taken."""

    name = "none"
    available = False

    async def get_number(self, service: str, country: str) -> SupplierNumber:
        raise NoNumbersAvailable("no supplier configured")

    async def get_status(self, order_id: str) -> SupplierStatus:
        return SupplierStatus(StatusKind.CANCELLED)

    async def cancel(self, order_id: str) -> None:
        pass

    async def finish(self, order_id: str) -> None:
        pass

    async def close(self) -> None:
        pass


def build_supplier(cfg: Settings) -> Supplier:
    if cfg.supplier == "burstotp":
        from app.suppliers.burstotp import BurstOtpSupplier

        s = BurstOtpSupplier(
            cfg.supplier_api_url or "http://burstotpapi.qd.je:8080",
            cfg.supplier_api_key,
            cfg.supplier_server_id,
        )
        if not s.available:
            log.error("SUPPLIER=burstotp but SUPPLIER_API_KEY is empty")
        return s
    if cfg.supplier == "smsactivate":
        from app.suppliers.smsactivate import SmsActivateSupplier

        s = SmsActivateSupplier(cfg.supplier_api_url, cfg.supplier_api_key, cfg.supplier_max_price)
        if not s.available:
            log.error("SUPPLIER=smsactivate but SUPPLIER_API_URL / SUPPLIER_API_KEY is empty")
        return s
    if cfg.supplier == "fake":
        from app.suppliers.fake import FakeSupplier

        log.warning("FAKE supplier is active. Numbers and OTPs are NOT real. Do not use in production!")
        return FakeSupplier(cfg.fake_otp_delay_seconds)
    log.warning("No number supplier configured. Purchases will show 'out of stock'.")
    return NoSupplier()


__all__ = [
    "CancelNotAllowed",
    "NoNumbersAvailable",
    "StatusKind",
    "Supplier",
    "SupplierError",
    "SupplierNumber",
    "SupplierStatus",
    "build_supplier",
]
