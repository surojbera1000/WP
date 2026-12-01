"""Client for the BurstOTP Developer API (https://burstotpapi.qd.je).

Billing model: you are only charged when an OTP actually arrives. Ordering a number and
cancelling it before any SMS costs nothing. This matches the bot's own refund logic:
the customer is refunded whenever no OTP is delivered, and on those orders you pay nothing.

Differences from the SMS-Activate protocol:
- JSON over HTTP, auth via the `X-API-Key` header.
- There is no separate order id: the phone number itself identifies the order.
- Service is a name like "Whatsapp(NoGuarante)"; there is no country parameter (India only).
"""

import asyncio
import logging
import re
import time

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

# India country code to prepend for display (API returns a 10-digit number).
COUNTRY_CODE = "91"
# If the API gives a dedicated code field, use it directly.
_CODE_FIELDS = ("code", "otp", "pin", "sms_code")
# Fields that hold the SMS body, in priority order.
_TEXT_FIELDS = ("text", "message", "sms", "body", "content", "msg", "full_text")
# A code right after a keyword like "code:" / "otp is" (handles the 181-872 dashed form).
_KEYWORD_RE = re.compile(r"(?:code|otp|pin|password|verification)\b\D{0,15}?(\d{3}[-\s]?\d{3}|\d{3,8})", re.I)
# A dashed group like 181-872, typical of WhatsApp.
_DASH_RE = re.compile(r"\b(\d{3})[-\s](\d{3})\b")
# Any standalone 3-8 digit run.
_PLAIN_RE = re.compile(r"\b(\d{3,8})\b")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _code_from_text(t: str) -> str | None:
    m = _KEYWORD_RE.search(t)
    if m:
        return _digits(m.group(1))
    m = _DASH_RE.search(t)
    if m:
        return m.group(1) + m.group(2)
    runs = _PLAIN_RE.findall(t)
    if runs:
        # Prefer a 6-digit run (the usual WhatsApp length), else the shortest plausible one.
        six = [r for r in runs if len(r) == 6]
        return six[0] if six else min(runs, key=len)
    return None


def extract_code(messages: list) -> str | None:
    """Pull the most likely OTP out of the inbox messages. Falls back to the raw SMS text."""
    texts: list[str] = []
    for m in messages:
        if isinstance(m, dict):
            for f in _CODE_FIELDS:
                if m.get(f):
                    return _digits(str(m[f])) or str(m[f])
            for f in _TEXT_FIELDS:
                if m.get(f):
                    texts.append(str(m[f]))
                    break
            else:
                texts.append(" ".join(str(v) for v in m.values() if v))
        elif m:
            texts.append(str(m))
    for t in texts:
        code = _code_from_text(t)
        if code:
            return code
    # No numeric code found: show the whole SMS so the customer still gets something useful.
    return texts[0].strip()[:64] if texts else None


class BurstOtpSupplier:
    name = "burstotp"

    def __init__(self, api_url: str, api_key: str, server_id: int | None = None, timeout: float = 25):
        self._url = (api_url or "http://burstotpapi.qd.je:8080").rstrip("/")
        self._key = api_key
        self._server_id = server_id  # if set, always use this cluster (overrides best-server pick)
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        self._best_id: int | None = None
        self._best_at: float = 0.0  # monotonic time the best server was last chosen

    @property
    def available(self) -> bool:
        return bool(self._url and self._key)

    async def _session_ok(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=self._timeout, headers={"X-API-Key": self._key}
            )
        return self._session

    async def _request(self, method: str, path: str, *, retries: int = 2, **kwargs) -> dict:
        # Read-only calls (status/cancel) retry on transient errors. The order call passes
        # retries=0 so a purchase can never create two numbers.
        session = await self._session_ok()
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                async with session.request(method, f"{self._url}{path}", **kwargs) as resp:
                    try:
                        data = await resp.json(content_type=None)
                    except Exception:
                        data = {"detail": (await resp.text())[:200]}
                    if resp.status in (401, 403):
                        raise SupplierError(f"auth failed ({resp.status})", "Supplier auth error. Contact admin.")
                    if resp.status == 402 or (isinstance(data, dict) and "insufficient" in str(data).lower()):
                        log.error("BurstOTP: supplier wallet low: %s", data)
                        raise NoNumbersAvailable("supplier balance low")
                    if resp.status >= 500 or resp.status == 429:
                        last_exc = SupplierError(f"HTTP {resp.status}")
                        if attempt < retries:
                            await asyncio.sleep(1.2 * (attempt + 1))
                            continue
                        raise last_exc
                    return data if isinstance(data, dict) else {"data": data}
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                last_exc = exc
                if attempt < retries:
                    await asyncio.sleep(1.2 * (attempt + 1))
        raise SupplierError(f"request failed: {last_exc}")

    async def _best_server(self) -> int | None:
        """Pick the cluster with the most numbers online (cached ~30s). None = random pool."""
        if self._server_id is not None:
            return self._server_id
        if time.monotonic() - self._best_at < 30:
            return self._best_id
        try:
            data = await self._request("GET", "/api/v1/servers")
            clusters = [c for c in (data.get("clusters") or []) if c.get("numbers_online", 0) > 0]
            if clusters:
                best = max(clusters, key=lambda c: c.get("numbers_online", 0))
                self._best_id = best.get("server_id")
        except SupplierError:
            self._best_id = None  # fall back to the random pool
        self._best_at = time.monotonic()
        return self._best_id

    async def get_number(self, service: str, country: str) -> SupplierNumber:
        body: dict = {"service": service}
        best = await self._best_server()
        if best is not None:
            body["server_id"] = best
        # retries=0: ordering must happen at most once. A retry could create a second number
        # (the first request may have succeeded server-side before a timeout/5xx reached us).
        data = await self._request("POST", "/api/v1/order", retries=0, json=body)
        if not data.get("success") or not data.get("number"):
            detail = str(data.get("detail") or data.get("message") or data)
            if any(w in detail.lower() for w in ("no number", "out of", "unavailable", "stock", "sold out")):
                raise NoNumbersAvailable(detail)
            raise SupplierError(f"order failed: {detail}")
        number = str(data["number"]).lstrip("+")
        phone = number if number.startswith(COUNTRY_CODE) else COUNTRY_CODE + number
        return SupplierNumber(order_id=number, phone=phone)

    async def get_status(self, order_id: str) -> SupplierStatus:
        data = await self._request("GET", "/api/v1/inbox", params={"number": order_id})
        messages = data.get("messages") or []
        if messages:
            code = extract_code(messages)
            if code:
                return SupplierStatus(StatusKind.CODE, code)
        return SupplierStatus(StatusKind.WAITING)

    async def cancel(self, order_id: str) -> None:
        data = await self._request("POST", "/api/v1/cancel", json={"number": order_id})
        if data.get("success"):
            return
        detail = str(data.get("detail") or data).lower()
        if "already" in detail or "charged" in detail or "received" in detail or "completed" in detail:
            raise CancelNotAllowed(detail)
        if "not found" in detail or "no order" in detail:
            return  # nothing to cancel
        raise SupplierError(f"cancel failed: {detail}")

    async def finish(self, order_id: str) -> None:
        # BurstOTP charges automatically when the OTP arrives; there is no finish step.
        return

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
