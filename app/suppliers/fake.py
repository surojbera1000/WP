"""TEST-ONLY supplier. Returns random numbers and a fake OTP after a delay.
Never use this in production: customers would pay for numbers that do not exist."""

import random
import time

from app.suppliers.base import CancelNotAllowed, StatusKind, SupplierNumber, SupplierStatus


class FakeSupplier:
    name = "fake"

    def __init__(self, otp_delay_seconds: int = 30):
        self._delay = otp_delay_seconds
        self._orders: dict[str, dict] = {}

    @property
    def available(self) -> bool:
        return True

    async def get_number(self, service: str, country: str) -> SupplierNumber:
        oid = str(random.randint(10**8, 10**9))
        phone = "91" + str(random.choice("6789")) + "".join(random.choices("0123456789", k=9))
        self._orders[oid] = {"t": time.monotonic(), "state": "wait"}
        return SupplierNumber(order_id=oid, phone=phone)

    async def get_status(self, order_id: str) -> SupplierStatus:
        o = self._orders.get(order_id)
        if o is None or o["state"] == "cancelled":
            return SupplierStatus(StatusKind.CANCELLED)
        if time.monotonic() - o["t"] >= self._delay:
            o["state"] = "code"
            return SupplierStatus(StatusKind.CODE, str(random.randint(100000, 999999)))
        return SupplierStatus(StatusKind.WAITING)

    async def cancel(self, order_id: str) -> None:
        o = self._orders.get(order_id)
        if o and o["state"] == "code":
            raise CancelNotAllowed("code already received")
        if o:
            o["state"] = "cancelled"

    async def finish(self, order_id: str) -> None:
        self._orders.pop(order_id, None)

    async def close(self) -> None:
        pass
