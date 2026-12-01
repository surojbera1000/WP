"""Runtime settings editable by admins from the bot (stored in the `settings` table)."""

from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from app.config import get_settings
from app.db.models import Setting
from app.db.session import get_session

# key -> (description, validator name)
EDITABLE_KEYS: dict[str, str] = {
    "store_name": "Store name shown in messages",
    "support_username": "Support username (without @)",
    "channel_username": "Channel username (without @)",
    "digital_products_url": "URL for the Digital Products button (empty = hidden)",
    "upi_id": "UPI ID for deposits, e.g. name@fam",
    "upi_name": "Payee name shown with the UPI ID",
    "min_deposit": "Minimum deposit in Rs",
    "max_deposit": "Maximum deposit in Rs",
    "referral_percent": "Referral bonus % of each approved deposit",
}
DECIMAL_KEYS = {"min_deposit", "max_deposit", "referral_percent"}
USERNAME_KEYS = {"support_username", "channel_username"}

_cache: dict[str, str] = {}


def _defaults() -> dict[str, str]:
    cfg = get_settings()
    return {
        "store_name": cfg.store_name,
        "support_username": cfg.support_username.lstrip("@"),
        "channel_username": cfg.channel_username.lstrip("@"),
        "digital_products_url": cfg.digital_products_url,
        "upi_id": "",
        "upi_name": "",
        "upi_qr_file_id": "",
        "min_deposit": "10",
        "max_deposit": "10000",
        "referral_percent": "5",
    }


async def load() -> None:
    _cache.clear()
    _cache.update(_defaults())
    async with get_session() as s:
        for row in await s.scalars(select(Setting)):
            _cache[row.key] = row.value


def get(key: str) -> str:
    if not _cache:
        _cache.update(_defaults())
    return _cache.get(key, "")


def get_decimal(key: str) -> Decimal:
    try:
        return Decimal(get(key) or "0")
    except InvalidOperation:
        return Decimal("0")


def validate(key: str, value: str) -> str:
    """Normalise and validate a value. Raises ValueError with a user-facing message."""
    value = value.strip()
    if key in USERNAME_KEYS:
        value = value.lstrip("@")
    if key in DECIMAL_KEYS:
        try:
            d = Decimal(value)
        except InvalidOperation:
            raise ValueError(f"{key} must be a number") from None
        if d < 0:
            raise ValueError(f"{key} cannot be negative")
        if key == "referral_percent" and d > 100:
            raise ValueError("referral_percent must be 0-100")
    if key == "digital_products_url" and value and not value.startswith(("https://", "http://", "tg://")):
        raise ValueError("URL must start with https://")
    if key == "upi_id" and value and "@" not in value:
        raise ValueError("UPI ID must look like name@bank")
    return value


async def set_value(key: str, value: str) -> None:
    async with get_session() as s:
        row = await s.get(Setting, key)
        if row is None:
            s.add(Setting(key=key, value=value))
        else:
            row.value = value
        await s.commit()
    _cache[key] = value
