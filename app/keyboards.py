from aiogram.filters.callback_data import CallbackData
from aiogram.types import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.models import Country, Order, utcnow
from app.services import store_settings
from app.utils import flag, money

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


def order_active(order: Order) -> InlineKeyboardMarkup:
    # Show the remaining free-cancel lock time right on the button.
    left = 0
    if order.cancel_available_at:
        left = int((order.cancel_available_at - utcnow()).total_seconds())
    if left > 0:
        m, s = divmod(left, 60)
        cancel_btn = btn(f"🔒 Cancel in {m}:{s:02d}", OrderCb(action="cancel", id=order.id), style=RED)
    else:
        cancel_btn = btn("❌ Cancel & Refund", OrderCb(action="cancel", id=order.id), style=RED)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [btn("🔄 Refresh Inbox", OrderCb(action="refresh", id=order.id), style=GREEN)],
            [cancel_btn],
            [home("🏠 Menu (Runs in Background)")],
        ]
    )


def order_completed(order: Order) -> InlineKeyboardMarkup:
    """Shown once the OTP arrives: a dedicated colourful button that copies the code."""
    rows: list[list[InlineKeyboardButton]] = []
    if order.otp:
        # Tapping this copies the code straight to the clipboard.
        rows.append([btn(f"📋 Copy Code · {order.otp}", copy=order.otp, style=GREEN)])
    rows.append(
        [
            btn("🔁 Buy Another", CountryCb(id=order.country_id), style=BLUE),
            home(),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def order_done(country_id: int | None = None) -> InlineKeyboardMarkup:
    rows = []
    if country_id:
        rows.append([btn("🔁 Buy Another", CountryCb(id=country_id), style=GREEN)])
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
