from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select

from app.db.models import Country, Deposit, DepositStatus, Order, OrderStatus, TxType, User, utcnow
from app.db.session import get_session
from app.services import wallet


@dataclass
class Stats:
    users: int
    users_today: int
    total_balance: Decimal
    orders_completed: int
    orders_active: int
    revenue: Decimal
    revenue_today: Decimal
    deposits_approved: Decimal
    deposits_pending: int


async def stats() -> Stats:
    day = utcnow() - timedelta(days=1)
    async with get_session() as s:
        def count(model, *where):
            return s.scalar(select(func.count()).select_from(model).where(*where))

        def total(col, *where):
            return s.scalar(select(func.coalesce(func.sum(col), 0)).where(*where))

        return Stats(
            users=await count(User) or 0,
            users_today=await count(User, User.created_at >= day) or 0,
            total_balance=Decimal(await total(User.balance) or 0),
            orders_completed=await count(Order, Order.status == OrderStatus.COMPLETED) or 0,
            orders_active=await count(Order, Order.status == OrderStatus.WAITING_OTP) or 0,
            revenue=Decimal(await total(Order.price, Order.status == OrderStatus.COMPLETED) or 0),
            revenue_today=Decimal(
                await total(Order.price, Order.status == OrderStatus.COMPLETED, Order.completed_at >= day) or 0
            ),
            deposits_approved=Decimal(
                await total(Deposit.credited, Deposit.status == DepositStatus.APPROVED) or 0
            ),
            deposits_pending=await count(Deposit, Deposit.status == DepositStatus.PENDING) or 0,
        )


async def adjust_balance(user_id: int, amount: Decimal, admin_id: int, note: str = "") -> Decimal:
    """Positive amount = credit, negative = debit. Raises InsufficientBalance / LookupError."""
    note = f"by admin {admin_id}" + (f": {note}" if note else "")
    async with get_session() as s:
        if await s.get(User, user_id) is None:
            raise LookupError("User not found")
        if amount > 0:
            bal = await wallet.credit(s, user_id, amount, TxType.ADMIN_CREDIT, note=note)
        else:
            bal = await wallet.debit(s, user_id, -amount, TxType.ADMIN_DEBIT, note=note)
        await s.commit()
        return bal


async def countries(service: str = "whatsapp") -> list[Country]:
    async with get_session() as s:
        q = select(Country).where(Country.service == service).order_by(Country.sort_order, Country.name)
        return list(await s.scalars(q))


async def set_price(code: str, price: Decimal, service: str = "whatsapp") -> Country | None:
    async with get_session() as s:
        c = await s.scalar(select(Country).where(Country.service == service, Country.code == code.upper()))
        if c is None:
            return None
        c.price = price
        await s.commit()
        return c


async def set_supplier_service(code: str, supplier_service: str, service: str = "whatsapp") -> Country | None:
    async with get_session() as s:
        c = await s.scalar(select(Country).where(Country.service == service, Country.code == code.upper()))
        if c is None:
            return None
        c.supplier_service = supplier_service
        await s.commit()
        return c


async def toggle_country(code: str, service: str = "whatsapp") -> Country | None:
    async with get_session() as s:
        c = await s.scalar(select(Country).where(Country.service == service, Country.code == code.upper()))
        if c is None:
            return None
        c.enabled = not c.enabled
        await s.commit()
        return c


async def upsert_country(
    code: str,
    dial_code: str,
    supplier_country: str,
    price: Decimal,
    name: str,
    service: str = "whatsapp",
    supplier_service: str = "wa",
) -> Country:
    async with get_session() as s:
        c = await s.scalar(select(Country).where(Country.service == service, Country.code == code.upper()))
        if c is None:
            c = Country(service=service, code=code.upper(), supplier_service=supplier_service)
            s.add(c)
        c.dial_code = dial_code if dial_code.startswith("+") else f"+{dial_code}"
        c.supplier_country = supplier_country
        c.price = price
        c.name = name
        c.enabled = True
        await s.commit()
        return c


async def find_order(order_id: int) -> tuple[Order, User] | None:
    async with get_session() as s:
        o = await s.get(Order, order_id)
        if o is None:
            return None
        return o, await s.get(User, o.user_id)
