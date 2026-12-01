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
        f"🟢 <b>{h(store_settings.get('store_name'))}</b>\n\n"
        f"{greet}, <b><i>{name}</i></b> 👋\n"
        "<i>Premium numbers, instant delivery, best prices.</i>\n"
        "━━━━━━━━━━━━━━━\n"
        f"👤 Name    : <b>{name}</b>\n"
        f"🆔 User ID : <code>{user.id}</code>\n"
        f"👛 Balance : <b>{money(user.balance)}</b>\n"
        f"🎁 Referrals: {referrals}\n"
        "━━━━━━━━━━━━━━━\n"
        f"{_support_block()}"
        "Choose a service below 👇"
    )


def countries_list() -> str:
    return "💬 <b>WhatsApp Numbers</b>\n\nChoose a country to continue 👇"


def no_countries() -> str:
    return "💬 <b>WhatsApp Numbers</b>\n\nNo countries are available right now. Please check back later."


def _mmss(seconds: int) -> str:
    m, s = divmod(max(0, int(seconds)), 60)
    return f"{m:02d}:{s:02d}"


def country_info(c: Country, balance: Decimal) -> str:
    cfg = get_settings()
    enough = balance >= c.price
    return (
        f"{flag(c.code)} <b>WhatsApp · {h(c.name)}</b> {h(c.dial_code)}\n"
        "━━━━━━━━━━━━━━━\n"
        f"💰 Price      : <b>{money(c.price)}</b> / number\n"
        f"👛 Balance    : {money(balance)}"
        + ("" if enough else "  ⚠️ <i>low</i>")
        + "\n"
        f"⏱ OTP window : {cfg.otp_window_minutes} min\n"
        f"🔑 Free cancel: after {cfg.cancel_lock_minutes} min (if no OTP)\n"
        "━━━━━━━━━━━━━━━\n"
        "<blockquote>💸 <b>100% Refund if:</b>\n"
        f"• no OTP within {cfg.otp_window_minutes} min\n"
        "• you cancel after the lock (no OTP yet)\n"
        "• stock / supplier fails\n\n"
        "❌ No refund once the OTP is delivered.</blockquote>\n"
        + (
            "\n✅ Tap <b>Buy Number</b> to continue."
            if enough
            else "\n⚠️ Balance too low. Add funds from 💰 Wallet first."
        )
    )


def searching(c: Country, balance: Decimal, elapsed: int, masked: str) -> str:
    """Animated 'searching for a number' screen shown during purchase."""
    return (
        "⚡️ <b>Searching Number</b> <i>(BurstOTP Node)</i>\n"
        "━━━━━━━━━━━━━━━\n"
        f"📦 Service : {h(c.supplier_service)}\n"
        f"📞 Testing : <code>{h(masked)}</code>\n"
        f"💰 Wallet  : {money(balance)} ({money(c.price)}/OTP)\n"
        f"⏳ Search Time : <b>{_mmss(elapsed)}</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "<i>Finding a clean number for you…</i>"
    )


def _order_header(o: Order) -> str:
    return (
        f"{flag('IN')} <b>WhatsApp · {h(o.country_name)}</b>  ·  #{o.id}\n"
        "━━━━━━━━━━━━━━━\n"
        f"📞 Number : <code>{h(phone(o.phone))}</code>\n"
        f"💰 Price  : {money(o.price)}\n"
        f"📌 Status : {STATUS_LABEL.get(o.status, o.status)}\n"
    )


def order(o: Order) -> str:
    text = _order_header(o)
    if o.status == OrderStatus.COMPLETED and o.otp:
        text += (
            "━━━━━━━━━━━━━━━\n"
            f"🔐 <b>OTP CODE</b>\n\n      <b><code>{h(o.otp)}</code></b>\n\n"
            "Tap the code above or the 📋 button below to copy it."
        )
    elif o.status == OrderStatus.WAITING_OTP:
        text += (
            f"⏰ Expires : {local_time(o.expires_at, '%I:%M %p')}\n"
            "━━━━━━━━━━━━━━━\n"
            "📲 Enter this number in WhatsApp.\n"
            "The OTP appears here <b>automatically</b> — you can leave this screen, "
            "it keeps running in the background."
        )
    elif o.refunded_at:
        text += f"━━━━━━━━━━━━━━━\n↩️ {money(o.price)} refunded to your wallet."
    return text


def otp_arrived(o: Order) -> str:
    return (
        "🎉 <b>OTP RECEIVED!</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"📞 Number : <code>{h(phone(o.phone))}</code>\n\n"
        f"🔐 <b>Code :  <code>{h(o.otp)}</code></b>\n"
        "━━━━━━━━━━━━━━━\n"
        "Tap the code to copy. Thank you for your order! 💚"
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
