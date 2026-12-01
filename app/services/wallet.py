"""Balance changes. Functions here run inside the caller's session and do NOT commit,
so they can be combined with other writes in one atomic transaction."""

from decimal import Decimal

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Transaction, TxType, User


class InsufficientBalance(Exception):
    pass


async def credit(
    s: AsyncSession,
    user_id: int,
    amount: Decimal,
    tx_type: TxType,
    *,
    order_id: int | None = None,
    deposit_id: int | None = None,
    note: str | None = None,
) -> Decimal:
    if amount <= 0:
        raise ValueError("credit amount must be positive")
    new_balance = await s.scalar(
        update(User).where(User.id == user_id).values(balance=User.balance + amount).returning(User.balance)
    )
    if new_balance is None:
        raise LookupError(f"user {user_id} not found")
    s.add(
        Transaction(
            user_id=user_id,
            type=tx_type,
            amount=amount,
            balance_after=new_balance,
            order_id=order_id,
            deposit_id=deposit_id,
            note=note,
        )
    )
    return Decimal(new_balance)


async def debit(
    s: AsyncSession,
    user_id: int,
    amount: Decimal,
    tx_type: TxType,
    *,
    order_id: int | None = None,
    note: str | None = None,
) -> Decimal:
    """Atomically subtract `amount`. The WHERE clause guarantees balance never goes negative,
    even with concurrent requests."""
    if amount <= 0:
        raise ValueError("debit amount must be positive")
    new_balance = await s.scalar(
        update(User)
        .where(User.id == user_id, User.balance >= amount)
        .values(balance=User.balance - amount)
        .returning(User.balance)
    )
    if new_balance is None:
        raise InsufficientBalance
    s.add(
        Transaction(
            user_id=user_id,
            type=tx_type,
            amount=-amount,
            balance_after=new_balance,
            order_id=order_id,
            note=note,
        )
    )
    return Decimal(new_balance)
