"""Background loop: polls OTPs, expires orders after the OTP window, recovers stuck orders."""

import asyncio
import logging
import time

from aiogram import Bot

from app.config import get_settings
from app.handlers.common import push_order_update
from app.services import orders
from app.suppliers import Supplier

log = logging.getLogger(__name__)

EXPIRY_EVERY = 15  # seconds
RECOVER_EVERY = 60
MAX_PARALLEL_CHECKS = 10


class OrderWorker:
    def __init__(self, bot: Bot, supplier: Supplier):
        self.bot = bot
        self.supplier = supplier
        self._task: asyncio.Task | None = None
        self._sem = asyncio.Semaphore(MAX_PARALLEL_CHECKS)

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="order-worker")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        poll = max(2, get_settings().otp_poll_seconds)
        last_expiry = last_recover = 0.0
        log.info("Order worker started (poll every %ss)", poll)
        while True:
            started = time.monotonic()
            try:
                await self._poll_otps()
                if started - last_expiry >= EXPIRY_EVERY:
                    await self._expire()
                    last_expiry = started
                if started - last_recover >= RECOVER_EVERY:
                    n = await orders.recover_stuck(self.supplier)
                    if n:
                        log.warning("Recovered and refunded %s stuck orders", n)
                    last_recover = started
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Order worker iteration failed")
            await asyncio.sleep(max(0.5, poll - (time.monotonic() - started)))

    async def _poll_otps(self) -> None:
        active = await orders.active_orders()
        if active:
            await asyncio.gather(*(self._check_one(o) for o in active))

    async def _check_one(self, order) -> None:
        async with self._sem:
            try:
                res = await orders.check(order, self.supplier)
                if res.newly_completed or res.newly_refunded:
                    await push_order_update(self.bot, res.order)
            except Exception:
                log.exception("Checking order %s failed", order.id)

    async def _expire(self) -> None:
        for order in await orders.expire_due(self.supplier):
            if order is not None:
                await push_order_update(self.bot, order)
