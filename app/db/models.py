from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Money = Numeric(12, 2)


def utcnow() -> datetime:
    """Naive UTC datetime. All timestamps in the DB are stored as naive UTC."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class OrderStatus(StrEnum):
    PENDING_NUMBER = "pending_number"
    WAITING_OTP = "waiting_otp"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    FAILED = "failed"


REFUNDABLE_STATUSES = (OrderStatus.PENDING_NUMBER, OrderStatus.WAITING_OTP)


class TxType(StrEnum):
    DEPOSIT = "deposit"
    PURCHASE = "purchase"
    REFUND = "refund"
    REFERRAL_BONUS = "referral_bonus"
    ADMIN_CREDIT = "admin_credit"
    ADMIN_DEBIT = "admin_debit"


class DepositStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class User(Base):
    __tablename__ = "users"

    # Telegram user id is used as primary key.
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    first_name: Mapped[str] = mapped_column(String(128), default="")
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    balance: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"), nullable=False)
    referred_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    referral_earnings: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"), nullable=False)
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Country(Base):
    """A sellable (service, country) pair with its price."""

    __tablename__ = "countries"
    __table_args__ = (UniqueConstraint("service", "code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    service: Mapped[str] = mapped_column(String(32), nullable=False)  # e.g. "whatsapp"
    code: Mapped[str] = mapped_column(String(8), nullable=False)  # ISO code, e.g. "IN"
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    dial_code: Mapped[str] = mapped_column(String(8), nullable=False)  # e.g. "+91"
    supplier_service: Mapped[str] = mapped_column(String(32), nullable=False)  # e.g. "wa"
    supplier_country: Mapped[str] = mapped_column(String(16), nullable=False)  # e.g. "22"
    price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_status_expires", "status", "expires_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    country_id: Mapped[int] = mapped_column(ForeignKey("countries.id"), nullable=False)
    service: Mapped[str] = mapped_column(String(32), nullable=False)
    country_name: Mapped[str] = mapped_column(String(64), nullable=False)
    price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=OrderStatus.PENDING_NUMBER, nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    supplier_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    otp: Mapped[str | None] = mapped_column(String(64), nullable=True)
    chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    cancel_available_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fail_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)


class Deposit(Base):
    __tablename__ = "deposits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)  # amount claimed by the user
    credited: Mapped[Decimal | None] = mapped_column(Money, nullable=True)  # amount approved by admin
    method: Mapped[str] = mapped_column(String(16), default="upi", nullable=False)
    txn_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default=DepositStatus.PENDING, nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Transaction(Base):
    """Ledger of every balance change. Unique constraints make refunds/credits idempotent."""

    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("type", "order_id", name="uq_tx_type_order"),
        UniqueConstraint("type", "deposit_id", name="uq_tx_type_deposit"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)  # signed
    balance_after: Mapped[Decimal] = mapped_column(Money, nullable=False)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    deposit_id: Mapped[int | None] = mapped_column(ForeignKey("deposits.id"), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")
