"""Order lifecycle: purchase -> waiting OTP -> completed | cancelled | expired | failed.

Every state change is a conditional UPDATE (`WHERE status = ...`), so concurrent actions
(poll job, user cancel, expiry job) can never both win. Refunds are guarded by
`refunded_at IS NULL` plus a unique ledger row, so a refund can never happen twice.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from sqlalchemy import select, update

from app.config import get_settings
from app.db.models import REFUNDABLE_STATUSES, Country, Order, OrderStatus, TxType, utcnow
from app.db.session import get_session
from app.services import wallet
from app.suppliers import CancelNotAllowed, StatusKind, Supplier, SupplierError

log = logging.getLogger(__name__)

MAX_ACTIVE_ORDERS_PER_USER = 3
_user_locks: dict[int, asyncio.Lock] = {}


def _lock(user_id: int) -> asyncio.Lock:
    lock = _user_locks.get(user_id)
    if lock is None:
        lock = _user_locks[user_id] = asyncio.Lock()
    return lock


class PurchaseError(Exception):
    def __init__(self, user_message: str, refunded: bool = False):
        super().__init__(user_message)
        self.user_message = user_message
        self.refunded = refunded


async def get(order_id: int) -> Order | None:
    async with get_session() as s:
        return await s.get(Order, order_id)


async def get_country(country_id: int) -> Country | None:
    async with get_session() as s:
        return await s.get(Country, country_id)


async def list_countries(service: str, only_enabled: bool = True) -> list[Country]:
    async with get_session() as s:
        q = select(Country).where(Country.service == service)
        if only_enabled:
            q = q.where(Country.enabled.is_(True))
        return list(await s.scalars(q.order_by(Country.sort_order, Country.name)))


async def recent_orders(user_id: int, limit: int = 10) -> list[Order]:
    async with get_session() as s:
        q = select(Order).where(Order.user_id == user_id).order_by(Order.id.desc()).limit(limit)
        return list(await s.scalars(q))


async def active_orders() -> list[Order]:
    async with get_session() as s:
        return list(await s.scalars(select(Order).where(Order.status == OrderStatus.WAITING_OTP)))


async def set_message(order_id: int, chat_id: int, message_id: int) -> None:
    async with get_session() as s:
        await s.execute(update(Order).where(Order.id == order_id).values(chat_id=chat_id, message_id=message_id))
        await s.commit()


async def purchase(user_id: int, country_id: int, supplier: Supplier) -> Order:
    if not supplier.available:
        raise PurchaseError("Out of stock right now. Please try again later.")
    lock = _lock(user_id)
    if lock.locked():
        raise PurchaseError("Your previous purchase is still processing, please wait.")
    async with lock:
        return await _purchase(user_id, country_id, supplier)


async def _purchase(user_id: int, country_id: int, supplier: Supplier) -> Order:
    cfg = get_settings()
    async with get_session() as s:
        country = await s.get(Country, country_id)
        if country is None or not country.enabled:
            raise PurchaseError("This country is not available right now.")
        active = await s.scalar(
            select(Order.id)
            .where(Order.user_id == user_id, Order.status.in_(REFUNDABLE_STATUSES))
            .offset(MAX_ACTIVE_ORDERS_PER_USER - 1)
            .limit(1)
        )
        if active is not None:
            raise PurchaseError(
                f"You already have {MAX_ACTIVE_ORDERS_PER_USER} active numbers. "
                "Wait for an OTP or cancel one first."
            )
        order = Order(
            user_id=user_id,
            country_id=country.id,
            service=country.service,
            country_name=country.name,
            price=country.price,
        )
        s.add(order)
        await s.flush()
        try:
            await wallet.debit(s, user_id, country.price, TxType.PURCHASE, order_id=order.id)
        except wallet.InsufficientBalance:
            await s.rollback()
            raise PurchaseError("Insufficient balance. Please add funds to your wallet.") from None
        await s.commit()
        supplier_service, supplier_country = country.supplier_service, country.supplier_country

    try:
        number = await supplier.get_number(supplier_service, supplier_country)
    except SupplierError as exc:
        log.warning("Order %s: get_number failed: %s", order.id, exc)
        await refund(order.id, OrderStatus.FAILED, reason=str(exc)[:255])
        raise PurchaseError(exc.user_message + "\nYour balance has been fully refunded.", refunded=True) from None
    except Exception as exc:  # unexpected: still never keep the money
        log.exception("Order %s: unexpected supplier error", order.id)
        await refund(order.id, OrderStatus.FAILED, reason=f"unexpected: {exc}"[:255])
        raise PurchaseError("Supplier error. Your balance has been fully refunded.", refunded=True) from None

    now = utcnow()
    async with get_session() as s:
        res = await s.execute(
            update(Order)
            .where(Order.id == order.id, Order.status == OrderStatus.PENDING_NUMBER)
            .values(
                status=OrderStatus.WAITING_OTP,
                phone=number.phone,
                supplier_order_id=number.order_id,
                cancel_available_at=now + timedelta(minutes=cfg.cancel_lock_minutes),
                expires_at=now + timedelta(minutes=cfg.otp_window_minutes),
            )
        )
        await s.commit()
        if res.rowcount != 1:  # recovered/refunded meanwhile (should not happen)
            await _safe_supplier_cancel(supplier, number.order_id)
            raise PurchaseError("Order could not be completed. Your balance has been refunded.", refunded=True)
        return await s.get(Order, order.id, populate_existing=True)


async def refund(order_id: int, new_status: OrderStatus, reason: str | None = None) -> bool:
    """Move a refundable order to `new_status` and return the money. Idempotent."""
    async with get_session() as s:
        row = (
            await s.execute(
                update(Order)
                .where(
                    Order.id == order_id,
                    Order.refunded_at.is_(None),
                    Order.status.in_(REFUNDABLE_STATUSES),
                )
                .values(status=new_status, refunded_at=utcnow(), fail_reason=reason)
                .returning(Order.user_id, Order.price)
            )
        ).first()
        if row is None:
            await s.rollback()
            return False
        await wallet.credit(s, row.user_id, row.price, TxType.REFUND, order_id=order_id, note=new_status)
        await s.commit()
        log.info("Order %s refunded (%s)", order_id, new_status)
        return True


async def complete(order_id: int, otp: str) -> bool:
    async with get_session() as s:
        res = await s.execute(
            update(Order)
            .where(Order.id == order_id, Order.status == OrderStatus.WAITING_OTP)
            .values(status=OrderStatus.COMPLETED, otp=otp[:64], completed_at=utcnow())
        )
        await s.commit()
        return res.rowcount == 1


@dataclass
class CheckResult:
    order: Order
    newly_completed: bool = False
    newly_refunded: bool = False


async def check(order: Order, supplier: Supplier) -> CheckResult:
    """Ask the supplier for the OTP and update the order. Safe to call repeatedly."""
    if order.status != OrderStatus.WAITING_OTP or not order.supplier_order_id:
        return CheckResult(order)
    try:
        st = await supplier.get_status(order.supplier_order_id)
    except SupplierError as exc:
        log.debug("Order %s status error: %s", order.id, exc)
        return CheckResult(order)
    if st.kind == StatusKind.CODE and st.code:
        if await complete(order.id, st.code):
            await supplier.finish(order.supplier_order_id)
            return CheckResult(await get(order.id), newly_completed=True)
    elif st.kind == StatusKind.CANCELLED:
        # Supplier cancelled on their side before an OTP: refund the customer.
        if await refund(order.id, OrderStatus.CANCELLED, reason="cancelled by supplier"):
            return CheckResult(await get(order.id), newly_refunded=True)
    return CheckResult(await get(order.id) or order)


class CancelOutcome(StrEnum):
    REFUNDED = "refunded"
    TOO_EARLY = "too_early"
    OTP_RECEIVED = "otp_received"
    NOT_ACTIVE = "not_active"
    FAILED = "failed"


@dataclass
class CancelResult:
    outcome: CancelOutcome
    order: Order | None = None
    seconds_left: int = 0


async def cancel(order_id: int, user_id: int, supplier: Supplier) -> CancelResult:
    order = await get(order_id)
    if order is None or order.user_id != user_id:
        return CancelResult(CancelOutcome.NOT_ACTIVE)
    if order.status != OrderStatus.WAITING_OTP:
        return CancelResult(CancelOutcome.NOT_ACTIVE, order)
    now = utcnow()
    if order.cancel_available_at and now < order.cancel_available_at:
        left = int((order.cancel_available_at - now).total_seconds()) + 1
        return CancelResult(CancelOutcome.TOO_EARLY, order, left)

    # Last check: an OTP may have just arrived.
    res = await check(order, supplier)
    if res.newly_completed or res.order.status == OrderStatus.COMPLETED:
        return CancelResult(CancelOutcome.OTP_RECEIVED, res.order)
    if res.newly_refunded:
        return CancelResult(CancelOutcome.REFUNDED, res.order)

    try:
        await supplier.cancel(order.supplier_order_id)
    except CancelNotAllowed:
        res = await check(order, supplier)
        if res.order.status == OrderStatus.COMPLETED:
            return CancelResult(CancelOutcome.OTP_RECEIVED, res.order)
        return CancelResult(CancelOutcome.FAILED, res.order)
    except SupplierError as exc:
        log.warning("Order %s cancel failed: %s", order.id, exc)
        return CancelResult(CancelOutcome.FAILED, order)

    if await refund(order.id, OrderStatus.CANCELLED, reason="cancelled by user"):
        return CancelResult(CancelOutcome.REFUNDED, await get(order.id))
    return CancelResult(CancelOutcome.NOT_ACTIVE, await get(order.id))


async def expire_due(supplier: Supplier) -> list[Order]:
    """Refund orders whose OTP window has passed. Returns orders that were refunded."""
    now = utcnow()
    async with get_session() as s:
        due = list(
            await s.scalars(
                select(Order).where(Order.status == OrderStatus.WAITING_OTP, Order.expires_at <= now)
            )
        )
    refunded: list[Order] = []
    for order in due:
        res = await check(order, supplier)  # OTP may have arrived at the last second
        if res.order.status != OrderStatus.WAITING_OTP:
            if res.newly_refunded:
                refunded.append(res.order)
            continue
        try:
            await supplier.cancel(order.supplier_order_id)
        except CancelNotAllowed:
            res = await check(order, supplier)
            if res.order.status == OrderStatus.COMPLETED:
                continue
        except SupplierError as exc:
            log.warning("Order %s expiry cancel failed (refunding anyway): %s", order.id, exc)
        if await refund(order.id, OrderStatus.EXPIRED, reason="no OTP within window"):
            refunded.append(await get(order.id))
    return refunded


async def recover_stuck(supplier: Supplier) -> int:
    """Orders left in PENDING_NUMBER (e.g. crash during purchase) are refunded."""
    cutoff = utcnow() - timedelta(minutes=2)
    async with get_session() as s:
        ids = list(
            await s.scalars(
                select(Order.id).where(Order.status == OrderStatus.PENDING_NUMBER, Order.created_at < cutoff)
            )
        )
    n = 0
    for oid in ids:
        if await refund(oid, OrderStatus.FAILED, reason="stuck in pending_number"):
            n += 1
    return n


async def _safe_supplier_cancel(supplier: Supplier, supplier_order_id: str) -> None:
    try:
        await supplier.cancel(supplier_order_id)
    except SupplierError:
        pass
