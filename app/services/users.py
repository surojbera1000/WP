from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db.models import Order, OrderStatus, Transaction, TxType, User
from app.db.session import get_session


async def get_or_create(tg_id: int, first_name: str, username: str | None) -> tuple[User, bool]:
    """Return (user, created). Keeps name/username in sync."""
    first_name = (first_name or "")[:128]
    async with get_session() as s:
        user = await s.get(User, tg_id)
        if user is None:
            user = User(id=tg_id, first_name=first_name, username=username, balance=Decimal("0"))
            s.add(user)
            try:
                await s.commit()
                return user, True
            except IntegrityError:  # created concurrently by another update
                await s.rollback()
                user = await s.get(User, tg_id)
                return user, False
        if user.first_name != first_name or user.username != username:
            user.first_name = first_name
            user.username = username
            await s.commit()
        return user, False


async def get(user_id: int) -> User | None:
    async with get_session() as s:
        return await s.get(User, user_id)


async def set_referrer(user_id: int, referrer_id: int) -> bool:
    """Set referrer once, only for a fresh user, never self."""
    if user_id == referrer_id:
        return False
    async with get_session() as s:
        user = await s.get(User, user_id)
        referrer = await s.get(User, referrer_id)
        if user is None or referrer is None or user.referred_by is not None:
            return False
        user.referred_by = referrer_id
        await s.commit()
        return True


async def referral_count(user_id: int) -> int:
    async with get_session() as s:
        return await s.scalar(select(func.count()).select_from(User).where(User.referred_by == user_id)) or 0


async def set_banned(user_id: int, banned: bool) -> bool:
    async with get_session() as s:
        user = await s.get(User, user_id)
        if user is None:
            return False
        user.is_banned = banned
        await s.commit()
        return True


@dataclass
class UserStats:
    orders_total: int
    orders_completed: int
    total_spent: Decimal
    total_deposited: Decimal


async def stats(user_id: int) -> UserStats:
    async with get_session() as s:
        total = await s.scalar(select(func.count()).select_from(Order).where(Order.user_id == user_id)) or 0
        done = (
            await s.scalar(
                select(func.count())
                .select_from(Order)
                .where(Order.user_id == user_id, Order.status == OrderStatus.COMPLETED)
            )
            or 0
        )
        spent = await s.scalar(
            select(func.coalesce(func.sum(Order.price), 0)).where(
                Order.user_id == user_id, Order.status == OrderStatus.COMPLETED
            )
        )
        deposited = await s.scalar(
            select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.user_id == user_id, Transaction.type == TxType.DEPOSIT
            )
        )
        return UserStats(total, done, Decimal(spent or 0), Decimal(deposited or 0))


async def all_ids() -> list[int]:
    async with get_session() as s:
        return list(await s.scalars(select(User.id).where(User.is_banned.is_(False))))
