from aiogram.filters.callback_data import CallbackData
from aiogram.types import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.models import Country, Order
from app.services import store_settings
from app.utils import flag, mask_number, money, plain_number

# Telegram inline button colours.
GREEN, BLUE, RED = "success", "primary", "danger"


class Nav(CallbackData, prefix="nav"):
    to: str  # main | wa | wallet | deposit | profile | orders | ref | support


class CountryCb(CallbackData, prefix="cty"):
    id: int


class BuyCb(CallbackData, prefix="buy"):
    id: int


class OrderCb(CallbackData, prefix="ord"):
    action: str  # refresh | cancel
    id: int


class SearchCancel(CallbackData, prefix="srch"):
    pass


class DepositReview(CallbackData, prefix="dep"):
    action: str  # ok | no
    id: int


def btn(
    text: str,
    cb: CallbackData | None = None,
    *,
    url: str | None = None,
    copy: str | None = None,
    style: str | None = None,
) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=text,
        callback_data=cb.pack() if cb else None,
        url=url,
        copy_text=CopyTextButton(text=copy) if copy else None,
        style=style,
    )


def home(text: str = "🏠 Main Menu", style: str = BLUE) -> InlineKeyboardButton:
    return btn(text, Nav(to="main"), style=style)


def back(to: str = "main", text: str = "◀️ Back") -> InlineKeyboardButton:
    return btn(text, Nav(to=to), style=RED)


def main_menu() -> InlineKeyboardMarkup:
    rows = [[btn("💬 WhatsApp Numbers", Nav(to="wa"), style=GREEN)]]
    products = store_settings.get("digital_products_url")
    if products:
        rows.append([btn("🛍 Digital Products", url=products, style=BLUE)])
    rows.append(
        [
            btn("💰 Wallet", Nav(to="wallet"), style=GREEN),
            btn("👤 Profile", Nav(to="profile"), style=BLUE),
        ]
    )
    rows.append(
        [
            btn("🎁 Referral", Nav(to="ref"), style=GREEN),
            btn("🎧 Support", Nav(to="support"), style=BLUE),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def countries(items: list[Country]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for c in items:
        kb.row(btn(f"{flag(c.code)} {c.name} {c.dial_code} · {money(c.price)}", CountryCb(id=c.id), style=GREEN))
    kb.row(back())
    return kb.as_markup()


def country_info(country_id: int, back_to: str = "wa") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [btn("✅ Buy Number", BuyCb(id=country_id), style=GREEN)],
            [back(back_to)],
        ]
    )


def searching() -> InlineKeyboardMarkup:
    """Shown during the live search — a single button to cancel it."""
    return InlineKeyboardMarkup(inline_keyboard=[[btn("❌ Cancel Search", SearchCancel(), style=RED)]])


def _rebuy_btn(country_id: int, phone: str | None, style: str) -> InlineKeyboardButton:
    label = f"🔁 Rebuy {mask_number(phone)}" if phone else "🔁 Rebuy Number"
    return btn(label, CountryCb(id=country_id), style=style)


def order_active(order: Order) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [btn("📋 Copy Number", copy=plain_number(order.phone), style=GREEN)],
            [
                btn("🔄 Refresh Inbox", OrderCb(action="refresh", id=order.id), style=BLUE),
                btn("⏭ Next Number", OrderCb(action="next", id=order.id), style=BLUE),
            ],
            [btn("❌ Cancel & Refund", OrderCb(action="cancel", id=order.id), style=RED)],
            [home("🏠 Menu (Runs in Background)")],
        ]
    )


def order_completed(order: Order) -> InlineKeyboardMarkup:
    """Shown once the OTP arrives: dedicated colourful buttons to copy the code and the number."""
    rows: list[list[InlineKeyboardButton]] = []
    if order.otp:
        rows.append([btn(f"📋 Copy Code · {order.otp}", copy=order.otp, style=GREEN)])
    if order.phone:
        rows.append([btn("📋 Copy Number", copy=plain_number(order.phone), style=BLUE)])
    rows.append([_rebuy_btn(order.country_id, order.phone, GREEN)])
    rows.append([home()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def order_done(country_id: int | None = None, phone: str | None = None) -> InlineKeyboardMarkup:
    rows = []
    if country_id:
        rows.append([_rebuy_btn(country_id, phone, GREEN)])
    rows.append([home()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def wallet() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [btn("➕ Add Funds (UPI)", Nav(to="deposit"), style=GREEN)],
            [back()],
        ]
    )


def cancel_deposit() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[btn("✖️ Cancel", Nav(to="wallet"), style=RED)]])


def done_home() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[home()]])


def profile() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[btn("📦 My Orders", Nav(to="orders"), style=GREEN)], [back()]]
    )


def referral(share_url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[btn("📤 Share Link", url=share_url, style=GREEN)], [back()]]
    )


def support() -> InlineKeyboardMarkup:
    rows = []
    sup = store_settings.get("support_username")
    ch = store_settings.get("channel_username")
    if sup:
        rows.append([btn("💬 Contact Support", url=f"https://t.me/{sup}", style=GREEN)])
    if ch:
        rows.append([btn("📢 Join Channel", url=f"https://t.me/{ch}", style=BLUE)])
    rows.append([back()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def deposit_review(deposit_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                btn("✅ Approve", DepositReview(action="ok", id=deposit_id), style=GREEN),
                btn("❌ Reject", DepositReview(action="no", id=deposit_id), style=RED),
            ]
        ]
    )
