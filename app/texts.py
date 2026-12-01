"""All customer-facing message templates (HTML parse mode)."""

from decimal import Decimal

from app.config import get_settings
from app.db.models import Country, Deposit, Order, OrderStatus, User
from app.services import store_settings
from app.utils import display_name, flag, h, local_time, money, phone

STATUS_LABEL = {
    OrderStatus.PENDING_NUMBER: "⏳ Getting number…",
    OrderStatus.WAITING_OTP: "⏳ Waiting for OTP…",
    OrderStatus.COMPLETED: "✅ OTP received",
    OrderStatus.CANCELLED: "↩️ Cancelled · refunded",
    OrderStatus.EXPIRED: "⌛ Expired · refunded",
    OrderStatus.FAILED: "⚠️ Failed · refunded",
}


def _support_block() -> str:
    sup = store_settings.get("support_username")
    ch = store_settings.get("channel_username")
    lines = []
    if ch:
        lines.append(f"Channel • @{h(ch)}")
    if sup:
        lines.append(f"Support • @{h(sup)}")
    if not lines:
        return ""
    return f"<b>{h(store_settings.get('store_name'))} SUPPORT:</b>\n" + "\n".join(lines) + "\n\n"


def welcome(user: User, referrals: int, is_new: bool) -> str:
    name = display_name(user.first_name, user.username)
    greet = "Welcome" if is_new else "Welcome back"
    return (
        f"🟢 <b>{h(store_settings.get('store_name'))}</b> 👍\n\n"
        f"{greet}, <b><i>{name}</i></b> 💐\n"
        "Access premium digital services, competitive prices,\n"
        "exclusive offers and instant delivery — all in one place 🛒.\n\n\n"
        f"{_support_block()}"
        f"Name: <b><i>{name}</i></b>\n"
        f"User ID: <code>{user.id}</code>\n"
        f"Balance: {money(user.balance)}\n"
        f"Referrals: {referrals}\n\n"
        "Choose a service below to continue."
    )


def countries_list() -> str:
    return "💬 <b>WhatsApp Numbers</b>\n\nSelect a country:"


def no_countries() -> str:
    return "💬 <b>WhatsApp Numbers</b>\n\nNo countries are available right now. Please check back later."


def country_info(c: Country, balance: Decimal) -> str:
    cfg = get_settings()
    return (
        f"💬 <b>WhatsApp · {h(c.name)}</b>\n\n"
        f"🌏 Country: {flag(c.code)} {h(c.name)} {h(c.dial_code)}\n"
        f"💰 Price: <b>{money(c.price)}</b>\n"
        f"👛 Your balance: {money(balance)}\n\n"
        f"🔢 <b>OTP window:</b> {cfg.otp_window_minutes} minutes\n"
        f"🔑 <b>Cancel:</b> available after {cfg.cancel_lock_minutes} minutes\n"
        "(before OTP arrives)\n\n"
        "<blockquote><b>Refund policy</b>\n"
        f"• Full auto-refund if no OTP within {cfg.otp_window_minutes} min\n"
        f"• Full refund if you cancel after the {cfg.cancel_lock_minutes} min lock (OTP not received)\n"
        "• Full refund if stock fails / supplier error at purchase\n"
        "• No refund after OTP is delivered</blockquote>\n\n"
        "✅ <b>Secure &amp; Safe</b>\n\n"
        "Price is fixed — you only pay the amount shown above.\n"
        f"Tap <b>Purchase</b> to buy {'an' if c.name[:1].upper() in 'AEIOU' else 'a'} "
        f"{h(c.name)} WhatsApp number."
    )


def order(o: Order) -> str:
    lines = [
        f"📱 <b>WhatsApp · {h(o.country_name)}</b>  #{o.id}\n",
        f"☎️ Number: <code>{h(phone(o.phone))}</code>",
        f"💰 Price: {money(o.price)}",
        f"📌 Status: {STATUS_LABEL.get(o.status, o.status)}",
    ]
    if o.status == OrderStatus.COMPLETED and o.otp:
        lines.append(f"\n🔐 <b>OTP: <code>{h(o.otp)}</code></b>")
    elif o.status == OrderStatus.WAITING_OTP:
        lines.append(f"⏰ Expires at: {local_time(o.expires_at, '%I:%M %p')}")
        lines.append(f"🔑 Cancel available from: {local_time(o.cancel_available_at, '%I:%M %p')}")
        lines.append("\nUse this number in WhatsApp. The OTP will appear here automatically.")
    elif o.refunded_at:
        lines.append(f"\n↩️ {money(o.price)} refunded to your wallet.")
    return "\n".join(lines)


def otp_arrived(o: Order) -> str:
    return (
        f"🔐 <b>OTP received!</b>\n\n"
        f"Number: <code>{h(phone(o.phone))}</code>\n"
        f"OTP: <code>{h(o.otp)}</code>\n\n"
        "Order completed. Thank you for shopping with us!"
    )


def order_refunded(o: Order, reason: str) -> str:
    return (
        f"↩️ <b>Order #{o.id} {reason}</b>\n\n"
        f"Number: <code>{h(phone(o.phone))}</code>\n"
        f"{money(o.price)} has been fully refunded to your wallet."
    )


def wallet(user: User, deposited: Decimal, spent: Decimal, recent: list[Deposit]) -> str:
    text = (
        "💰 <b>Wallet</b>\n\n"
        f"Balance: <b>{money(user.balance)}</b>\n"
        f"Total deposited: {money(deposited)}\n"
        f"Total spent: {money(spent)}\n"
    )
    if recent:
        icons = {"pending": "⏳", "approved": "✅", "rejected": "❌"}
        text += "\n<b>Recent deposits</b>\n" + "\n".join(
            f"{icons.get(d.status, '•')} {money(d.credited or d.amount)} · <code>{h(d.txn_id)}</code> · "
            f"{local_time(d.created_at, '%d %b')}"
            for d in recent
        )
    return text


def deposit_ask_amount() -> str:
    return (
        "➕ <b>Add Funds</b>\n\n"
        f"Send the amount you want to add (min {money(store_settings.get_decimal('min_deposit'))}, "
        f"max {money(store_settings.get_decimal('max_deposit'))}).\n\nExample: <code>100</code>"
    )


def deposit_pay(amount: Decimal) -> str:
    upi = h(store_settings.get("upi_id"))
    name = store_settings.get("upi_name")
    return (
        "💳 <b>Pay via UPI</b>\n\n"
        f"Amount: <b>{money(amount)}</b>\n"
        f"UPI ID: <code>{upi}</code>\n"
        + (f"Name: {h(name)}\n" if name else "")
        + "\n<b>Steps</b>\n"
        f"1. Pay exactly <b>{money(amount)}</b> to the UPI ID above (FamPay or any UPI app), "
        "or scan the QR code.\n"
        "2. Copy the <b>Transaction ID / UTR</b> from the payment receipt.\n"
        "3. Send it here as a message.\n\n"
        "⚠️ Your balance is added after verification. Fake or reused IDs are rejected."
    )


def deposit_submitted(dep: Deposit) -> str:
    return (
        "✅ <b>Deposit submitted</b>\n\n"
        f"Request: #{dep.id}\n"
        f"Amount: {money(dep.amount)}\n"
        f"Transaction ID: <code>{h(dep.txn_id)}</code>\n\n"
        "We will verify your payment shortly and notify you here."
    )


def deposit_admin(dep: Deposit, user: User) -> str:
    uname = f"@{h(user.username)}" if user.username else "-"
    return (
        f"💳 <b>New deposit #{dep.id}</b>\n\n"
        f"User: {display_name(user.first_name, user.username)} ({uname})\n"
        f"User ID: <code>{user.id}</code>\n"
        f"Amount: <b>{money(dep.amount)}</b>\n"
        f"Transaction ID: <code>{h(dep.txn_id)}</code>\n"
        f"Time: {local_time(dep.created_at)}\n\n"
        "Check this Transaction ID in your FamPay/UPI app before approving.\n"
        f"Different amount received? Use <code>/approve {dep.id} AMOUNT</code>"
    )


def profile(user: User, orders_total: int, orders_done: int, spent: Decimal, referrals: int) -> str:
    uname = f"@{h(user.username)}" if user.username else "-"
    return (
        "👤 <b>Profile</b>\n\n"
        f"Name: <b>{display_name(user.first_name, user.username)}</b>\n"
        f"Username: {uname}\n"
        f"User ID: <code>{user.id}</code>\n"
        f"Balance: {money(user.balance)}\n"
        f"Joined: {local_time(user.created_at, '%d %b %Y')}\n\n"
        f"📦 Orders: {orders_total} (completed {orders_done})\n"
        f"💸 Total spent: {money(spent)}\n"
        f"🎁 Referrals: {referrals}"
    )


def orders_list(items: list[Order]) -> str:
    if not items:
        return "📦 <b>My Orders</b>\n\nYou have no orders yet."
    rows = []
    for o in items:
        rows.append(
            f"#{o.id} · {h(o.country_name)} · <code>{h(phone(o.phone))}</code>\n"
            f"   {STATUS_LABEL.get(o.status, o.status)} · {money(o.price)}"
            + (f" · OTP <code>{h(o.otp)}</code>" if o.otp else "")
            + f" · {local_time(o.created_at, '%d %b %I:%M %p')}"
        )
    return "📦 <b>My Orders</b> (last 10)\n\n" + "\n".join(rows)


def referral(link: str, count: int, earned: Decimal) -> str:
    p = store_settings.get_decimal("referral_percent")
    return (
        "🎁 <b>Referral Program</b>\n\n"
        f"Invite friends and earn <b>{p.normalize():f}%</b> of every deposit they make — forever.\n\n"
        f"🔗 Your link:\n<code>{h(link)}</code>\n\n"
        f"👥 Referrals: {count}\n"
        f"💰 Earned: {money(earned)}"
    )


def support() -> str:
    block = _support_block()
    return "🎧 <b>Support</b>\n\n" + (
        block + "Message us for any problem with orders or deposits.\nPlease share your User ID."
        if block
        else "Support contact will be available soon."
    )
