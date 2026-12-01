"""UPI (FamPay or any UPI app) deposits verified by Transaction ID.

FamPay has no public merchant API, so a user submits the Transaction ID / UTR and an admin
checks it in the FamPay app, then approves. The Transaction ID is unique in the DB, so the
same payment can never be credited twice.
"""

import re
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.db.models import Deposit, DepositStatus, TxType, User, utcnow
from app.db.session import get_session
from app.services import store_settings, wallet

TXN_ID_RE = re.compile(r"^[A-Za-z0-9]{8,40}$")
MAX_PENDING_PER_USER = 3


class DepositError(Exception):
    pass


def normalise_txn_id(raw: str) -> str:
    txn = re.sub(r"[\s\-]", "", raw or "").upper()
    if not TXN_ID_RE.fullmatch(txn):
        raise DepositError(
            "Invalid Transaction ID. Send the UPI Transaction ID / UTR (letters and digits, 8-40 chars)."
        )
    return txn


async def create(user_id: int, amount: Decimal, raw_txn_id: str) -> Deposit:
    txn = normalise_txn_id(raw_txn_id)
    async with get_session() as s:
        pending = await s.scalar(
            select(func.count())
            .select_from(Deposit)
            .where(Deposit.user_id == user_id, Deposit.status == DepositStatus.PENDING)
        )
        if pending >= MAX_PENDING_PER_USER:
            raise DepositError("You already have pending deposits. Please wait until they are verified.")
        if await s.scalar(select(Deposit.id).where(Deposit.txn_id == txn)):
            raise DepositError("This Transaction ID has already been submitted.")
        dep = Deposit(user_id=user_id, amount=amount, txn_id=txn)
        s.add(dep)
        try:
            await s.commit()
        except IntegrityError:
            await s.rollback()
            raise DepositError("This Transaction ID has already been submitted.") from None
        return dep


async def get(deposit_id: int) -> Deposit | None:
    async with get_session() as s:
        return await s.get(Deposit, deposit_id)


async def list_pending(limit: int = 20) -> list[Deposit]:
    async with get_session() as s:
        q = select(Deposit).where(Deposit.status == DepositStatus.PENDING).order_by(Deposit.id).limit(limit)
        return list(await s.scalars(q))


async def recent_for_user(user_id: int, limit: int = 5) -> list[Deposit]:
    async with get_session() as s:
        q = select(Deposit).where(Deposit.user_id == user_id).order_by(Deposit.id.desc()).limit(limit)
        return list(await s.scalars(q))


@dataclass
class ApproveResult:
    deposit: Deposit
    new_balance: Decimal
    referrer_id: int | None = None
    referral_bonus: Decimal = Decimal("0")


async def approve(deposit_id: int, admin_id: int, amount: Decimal | None = None) -> ApproveResult | None:
    """Approve once. Returns None if the deposit is not pending (already handled)."""
    async with get_session() as s:
        dep = await s.get(Deposit, deposit_id)
        if dep is None:
            return None
        credit_amount = amount if amount is not None else dep.amount
        if credit_amount <= 0:
            raise DepositError("Amount must be positive.")
        res = await s.execute(
            update(Deposit)
            .where(Deposit.id == deposit_id, Deposit.status == DepositStatus.PENDING)
            .values(
                status=DepositStatus.APPROVED,
                credited=credit_amount,
                reviewed_by=admin_id,
                reviewed_at=utcnow(),
            )
        )
        if res.rowcount != 1:
            await s.rollback()
            return None
        balance = await wallet.credit(
            s, dep.user_id, credit_amount, TxType.DEPOSIT, deposit_id=dep.id, note=f"UPI {dep.txn_id}"
        )

        result = ApproveResult(deposit=dep, new_balance=balance)
        user = await s.get(User, dep.user_id)
        percent = store_settings.get_decimal("referral_percent")
        if user and user.referred_by and percent > 0:
            bonus = (credit_amount * percent / 100).quantize(Decimal("0.01"))
            if bonus > 0:
                await wallet.credit(
                    s,
                    user.referred_by,
                    bonus,
                    TxType.REFERRAL_BONUS,
                    deposit_id=dep.id,
                    note=f"from user {user.id}",
                )
                await s.execute(
                    update(User)
                    .where(User.id == user.referred_by)
                    .values(referral_earnings=User.referral_earnings + bonus)
                )
                result.referrer_id = user.referred_by
                result.referral_bonus = bonus
        await s.commit()
        await s.refresh(dep)
        return result


async def reject(deposit_id: int, admin_id: int) -> Deposit | None:
    async with get_session() as s:
        res = await s.execute(
            update(Deposit)
            .where(Deposit.id == deposit_id, Deposit.status == DepositStatus.PENDING)
            .values(status=DepositStatus.REJECTED, reviewed_by=admin_id, reviewed_at=utcnow())
        )
        await s.commit()
        if res.rowcount != 1:
            return None
        return await s.get(Deposit, deposit_id)
