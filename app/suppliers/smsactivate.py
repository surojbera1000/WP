"""Client for the SMS-Activate compatible protocol (`handler_api.php`).

Many number suppliers expose this same API (getNumber / getStatus / setStatus),
so switching supplier is usually only a change of SUPPLIER_API_URL and SUPPLIER_API_KEY.
"""

import asyncio
import logging

import aiohttp

from app.suppliers.base import (
    CancelNotAllowed,
    NoNumbersAvailable,
    StatusKind,
    SupplierError,
    SupplierNumber,
    SupplierStatus,
)

log = logging.getLogger(__name__)

STATUS_CANCEL = 8
STATUS_FINISH = 6


class SmsActivateSupplier:
    name = "smsactivate"

    def __init__(self, api_url: str, api_key: str, max_price: str = "", timeout: float = 20):
        self._url = api_url
        self._key = api_key
        self._max_price = max_price
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None

    @property
    def available(self) -> bool:
        return bool(self._url and self._key)

    async def _call(self, retries: int = 2, **params: str) -> str:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        params = {"api_key": self._key, **{k: str(v) for k, v in params.items()}}
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                async with self._session.get(self._url, params=params) as resp:
                    text = (await resp.text()).strip()
                    if resp.status >= 500:
                        raise SupplierError(f"HTTP {resp.status}: {text[:200]}")
                    return text
            except (aiohttp.ClientError, asyncio.TimeoutError, SupplierError) as exc:
                last_exc = exc
                if attempt < retries:
                    await asyncio.sleep(1.5 * (attempt + 1))
        raise SupplierError(f"request failed: {last_exc}")

    async def get_number(self, service: str, country: str) -> SupplierNumber:
        params = {"action": "getNumber", "service": service, "country": country}
        if self._max_price:
            params["maxPrice"] = self._max_price
        # No retries here: a retried getNumber could buy two numbers.
        text = await self._call(retries=0, **params)
        if text.startswith("ACCESS_NUMBER:"):
            _, order_id, phone = text.split(":", 2)
            return SupplierNumber(order_id=order_id, phone=phone)
        if text in ("NO_NUMBERS", "WRONG_MAX_PRICE") or text.startswith("WRONG_MAX_PRICE"):
            raise NoNumbersAvailable(text)
        if text in ("NO_BALANCE", "BAD_KEY", "ERROR_SQL", "BANNED") or text.startswith("BANNED"):
            log.error("Supplier account problem: %s", text)
        raise SupplierError(f"getNumber: {text}")

    async def get_status(self, order_id: str) -> SupplierStatus:
        text = await self._call(action="getStatus", id=order_id)
        if text.startswith("STATUS_OK:"):
            return SupplierStatus(StatusKind.CODE, text.split(":", 1)[1].strip())
        if text.startswith("STATUS_WAIT_RETRY:"):
            return SupplierStatus(StatusKind.CODE, text.split(":", 1)[1].strip())
        if text in ("STATUS_WAIT_CODE", "STATUS_WAIT_RESEND"):
            return SupplierStatus(StatusKind.WAITING)
        if text in ("STATUS_CANCEL", "NO_ACTIVATION"):
            return SupplierStatus(StatusKind.CANCELLED)
        raise SupplierError(f"getStatus: {text}")

    async def cancel(self, order_id: str) -> None:
        text = await self._call(action="setStatus", id=order_id, status=STATUS_CANCEL)
        if text in ("ACCESS_CANCEL", "ACCESS_CANCEL_ALREADY", "STATUS_CANCEL"):
            return
        if text in ("EARLY_CANCEL_DENIED", "BAD_STATUS", "ACCESS_ACTIVATION"):
            raise CancelNotAllowed(f"cancel: {text}", "Cancel is not possible right now.")
        raise SupplierError(f"cancel: {text}")

    async def finish(self, order_id: str) -> None:
        try:
            await self._call(action="setStatus", id=order_id, status=STATUS_FINISH)
        except SupplierError as exc:  # finishing is best effort
            log.warning("finish %s failed: %s", order_id, exc)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
