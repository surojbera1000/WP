from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from html import escape
from zoneinfo import ZoneInfo

from app.config import get_settings


def money(value: Decimal | int | float | None) -> str:
    d = Decimal(value or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = f"{d:,.2f}"
    if text.endswith(".00"):
        text = text[:-3]
    return f"₹{text}"


def parse_amount(text: str) -> Decimal | None:
    try:
        d = Decimal(text.strip().replace(",", "").lstrip("₹").strip())
    except (InvalidOperation, AttributeError):
        return None
    if not d.is_finite() or d <= 0:
        return None
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def flag(code: str) -> str:
    code = (code or "").upper()
    if len(code) != 2 or not code.isalpha():
        return "🌐"
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in code)


def phone(number: str | None) -> str:
    if not number:
        return "-"
    return number if number.startswith("+") else f"+{number}"


def plain_number(number: str | None) -> str:
    """National number only (no + and no country code), e.g. 919135990866 -> 9135990866.
    This is what the user types into WhatsApp after the +91 is already selected."""
    p = (number or "").lstrip("+")
    return p[-10:] if len(p) > 10 else p


def mask_number(number: str | None) -> str:
    """Masked national number for labels, e.g. 9135990866 -> 91359*****."""
    p = plain_number(number)
    if len(p) < 6:
        return p or "number"
    return p[:5] + "*" * (len(p) - 5)


def local_time(dt: datetime | None, fmt: str = "%d %b %Y, %I:%M %p") -> str:
    if dt is None:
        return "-"
    tz = ZoneInfo(get_settings().timezone)
    return dt.replace(tzinfo=timezone.utc).astimezone(tz).strftime(fmt)


def h(text: object) -> str:
    """HTML-escape user-provided text."""
    return escape(str(text or ""), quote=False)


def display_name(first_name: str | None, username: str | None) -> str:
    return h(first_name or (f"@{username}" if username else "User"))
