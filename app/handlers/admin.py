import asyncio
import logging
from decimal import Decimal

from aiogram import Router
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from app import keyboards as kb
from app import texts
from app.handlers.common import IsAdmin, safe_send
from app.services import admin as admin_svc
from app.services import deposits, store_settings, users
from app.services.wallet import InsufficientBalance
from app.utils import display_name, flag, h, local_time, money, parse_amount, phone

log = logging.getLogger(__name__)
router = Router(name="admin")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

HELP = """🛠 <b>Admin Panel</b>

<b>Stats</b>
/stats — store statistics

<b>Deposits</b>
/pending — pending deposits
/approve ID [AMOUNT] — approve (optionally a different amount)
/reject ID — reject

<b>Users</b>
/user ID — user info
/addbal ID AMOUNT [note] — add balance
/cutbal ID AMOUNT [note] — deduct balance
/ban ID · /unban ID
/broadcast — reply to any message to send it to all users

<b>Catalogue (WhatsApp)</b>
/countries — list countries and prices
/setprice CODE PRICE — e.g. <code>/setprice IN 25</code>
/setservice CODE NAME — supplier service name
  e.g. <code>/setservice IN Whatsapp(NoGuarante)</code>
/togglecountry CODE — enable/disable
/addcountry CODE DIAL SUPPLIER_ID PRICE NAME
  e.g. <code>/addcountry BD +880 60 30 Bangladesh</code>
/order ID — order info

<b>Settings</b>
/settings — show settings
/set KEY VALUE — e.g. <code>/set upi_id yourname@fam</code>
/setqr — reply to a QR photo to use it for deposits (/setqr off to remove)"""


def _args(command: CommandObject) -> list[str]:
    return (command.args or "").split()


@router.message(Command("admin"))
async def cmd_admin(message: Message):
    await message.answer(HELP)


@router.message(Command("stats"))
async def cmd_stats(message: Message):
    s = await admin_svc.stats()
    await message.answer(
        "📊 <b>Statistics</b>\n\n"
        f"👥 Users: {s.users} (+{s.users_today} in 24h)\n"
        f"👛 Total user balance: {money(s.total_balance)}\n\n"
        f"✅ Completed orders: {s.orders_completed}\n"
        f"⏳ Active orders: {s.orders_active}\n"
        f"💰 Sales: {money(s.revenue)} ({money(s.revenue_today)} in 24h)\n\n"
        f"💳 Approved deposits: {money(s.deposits_approved)}\n"
        f"🕓 Pending deposits: {s.deposits_pending}"
    )


# ---------- deposits ----------


async def _do_approve(message_or_cb, admin_id: int, dep_id: int, amount: Decimal | None) -> str:
    try:
        res = await deposits.approve(dep_id, admin_id, amount)
    except deposits.DepositError as exc:
        return f"❗ {h(exc)}"
    if res is None:
        dep = await deposits.get(dep_id)
        return f"Deposit #{dep_id} not found." if dep is None else f"Deposit #{dep_id} is already {dep.status}."
    bot = message_or_cb.bot
    credited = res.deposit.credited
    await safe_send(
        bot,
        res.deposit.user_id,
        f"✅ <b>Deposit approved</b>\n\n{money(credited)} has been added to your wallet.\n"
        f"New balance: <b>{money(res.new_balance)}</b>",
        kb.main_menu(),
    )
    if res.referrer_id:
        await safe_send(
            bot,
            res.referrer_id,
            f"🎁 You earned a referral bonus of <b>{money(res.referral_bonus)}</b>!",
        )
    return f"✅ Deposit #{dep_id} approved: {money(credited)} credited to <code>{res.deposit.user_id}</code>."


async def _do_reject(message_or_cb, admin_id: int, dep_id: int) -> str:
    dep = await deposits.reject(dep_id, admin_id)
    if dep is None:
        d = await deposits.get(dep_id)
        return f"Deposit #{dep_id} not found." if d is None else f"Deposit #{dep_id} is already {d.status}."
    await safe_send(
        message_or_cb.bot,
        dep.user_id,
        f"❌ <b>Deposit rejected</b>\n\nTransaction ID <code>{h(dep.txn_id)}</code> could not be verified.\n"
        "If you think this is a mistake, contact support with your payment screenshot.",
        kb.support(),
    )
    return f"❌ Deposit #{dep_id} rejected."


@router.callback_query(kb.DepositReview.filter())
async def on_review(cb: CallbackQuery, callback_data: kb.DepositReview):
    if callback_data.action == "ok":
        result = await _do_approve(cb, cb.from_user.id, callback_data.id, None)
    else:
        result = await _do_reject(cb, cb.from_user.id, callback_data.id)
    if isinstance(cb.message, Message) and cb.message.html_text:
        await cb.message.edit_text(f"{cb.message.html_text}\n\n<b>{result}</b>", reply_markup=None)
    await cb.answer(result.replace("<code>", "").replace("</code>", "")[:190])


@router.message(Command("approve"))
async def cmd_approve(message: Message, command: CommandObject):
    a = _args(command)
    if not a or not a[0].isdigit():
        await message.answer("Usage: /approve ID [AMOUNT]")
        return
    amount = None
    if len(a) > 1:
        amount = parse_amount(a[1])
        if amount is None:
            await message.answer("Invalid amount.")
            return
    await message.answer(await _do_approve(message, message.from_user.id, int(a[0]), amount))


@router.message(Command("reject"))
async def cmd_reject(message: Message, command: CommandObject):
    a = _args(command)
    if not a or not a[0].isdigit():
        await message.answer("Usage: /reject ID")
        return
    await message.answer(await _do_reject(message, message.from_user.id, int(a[0])))


@router.message(Command("pending"))
async def cmd_pending(message: Message):
    items = await deposits.list_pending()
    if not items:
        await message.answer("No pending deposits. 🎉")
        return
    for dep in items:
        user = await users.get(dep.user_id)
        await message.answer(texts.deposit_admin(dep, user), reply_markup=kb.deposit_review(dep.id))


# ---------- users ----------


@router.message(Command("user"))
async def cmd_user(message: Message, command: CommandObject):
    a = _args(command)
    if not a or not a[0].isdigit():
        await message.answer("Usage: /user ID")
        return
    user = await users.get(int(a[0]))
    if user is None:
        await message.answer("User not found.")
        return
    st = await users.stats(user.id)
    refs = await users.referral_count(user.id)
    await message.answer(
        f"👤 <b>{display_name(user.first_name, user.username)}</b>"
        f" {'@' + h(user.username) if user.username else ''}\n"
        f"ID: <code>{user.id}</code>\n"
        f"Balance: {money(user.balance)}\n"
        f"Deposited: {money(st.total_deposited)} · Spent: {money(st.total_spent)}\n"
        f"Orders: {st.orders_total} (completed {st.orders_completed})\n"
        f"Referrals: {refs} · Earned: {money(user.referral_earnings)}\n"
        f"Referred by: {user.referred_by or '-'}\n"
        f"Banned: {'yes' if user.is_banned else 'no'}\n"
        f"Joined: {local_time(user.created_at)}"
    )


async def _adjust(message: Message, command: CommandObject, sign: int):
    a = _args(command)
    amount = parse_amount(a[1]) if len(a) > 1 else None
    if len(a) < 2 or not a[0].isdigit() or amount is None:
        await message.answer(f"Usage: /{command.command} USER_ID AMOUNT [note]")
        return
    try:
        bal = await admin_svc.adjust_balance(int(a[0]), amount * sign, message.from_user.id, " ".join(a[2:]))
    except LookupError:
        await message.answer("User not found.")
        return
    except InsufficientBalance:
        await message.answer("User balance is lower than that amount.")
        return
    verb = "added to" if sign > 0 else "deducted from"
    await message.answer(f"✅ {money(amount)} {verb} <code>{a[0]}</code>. New balance: {money(bal)}")
    if sign > 0:
        await safe_send(
            message.bot, int(a[0]), f"💰 {money(amount)} has been added to your wallet.\nBalance: {money(bal)}"
        )


@router.message(Command("addbal"))
async def cmd_addbal(message: Message, command: CommandObject):
    await _adjust(message, command, 1)


@router.message(Command("cutbal"))
async def cmd_cutbal(message: Message, command: CommandObject):
    await _adjust(message, command, -1)


@router.message(Command("ban", "unban"))
async def cmd_ban(message: Message, command: CommandObject):
    a = _args(command)
    if not a or not a[0].isdigit():
        await message.answer(f"Usage: /{command.command} USER_ID")
        return
    ok = await users.set_banned(int(a[0]), command.command == "ban")
    await message.answer(f"✅ User {a[0]} {command.command}ned." if ok else "User not found.")


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message):
    src = message.reply_to_message
    if src is None:
        await message.answer("Reply to the message you want to broadcast with /broadcast")
        return
    ids = await users.all_ids()
    status = await message.answer(f"📣 Broadcasting to {len(ids)} users…")
    sent = failed = 0
    for uid in ids:
        try:
            await src.copy_to(uid)
            sent += 1
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
            try:
                await src.copy_to(uid)
                sent += 1
            except Exception:
                failed += 1
        except TelegramForbiddenError:
            failed += 1
        except Exception as exc:
            log.debug("broadcast to %s failed: %s", uid, exc)
            failed += 1
        await asyncio.sleep(0.05)  # stay under Telegram's ~30 msg/s limit
    await status.edit_text(f"📣 Broadcast finished. Sent: {sent}, failed: {failed}")


# ---------- catalogue ----------


@router.message(Command("countries"))
async def cmd_countries(message: Message):
    items = await admin_svc.countries()
    if not items:
        await message.answer("No countries. Add one with /addcountry")
        return
    lines = [
        f"{'✅' if c.enabled else '⛔'} {flag(c.code)} <b>{c.code}</b> {h(c.name)} {c.dial_code} · "
        f"{money(c.price)} · supplier id {h(c.supplier_country)}"
        for c in items
    ]
    await message.answer("🌍 <b>WhatsApp countries</b>\n\n" + "\n".join(lines))


@router.message(Command("setprice"))
async def cmd_setprice(message: Message, command: CommandObject):
    a = _args(command)
    price = parse_amount(a[1]) if len(a) == 2 else None
    if price is None:
        await message.answer("Usage: /setprice CODE PRICE  (e.g. /setprice IN 25)")
        return
    c = await admin_svc.set_price(a[0], price)
    await message.answer(f"✅ {c.name} price set to {money(c.price)}" if c else "Country not found.")


@router.message(Command("setservice"))
async def cmd_setservice(message: Message, command: CommandObject):
    parts = (command.args or "").split(maxsplit=1)
    if len(parts) != 2:
        await message.answer(
            "Usage: /setservice CODE SUPPLIER_SERVICE\n"
            "e.g. <code>/setservice IN Whatsapp(NoGuarante)</code>"
        )
        return
    c = await admin_svc.set_supplier_service(parts[0], parts[1].strip())
    await message.answer(
        f"✅ {c.name}: supplier service = <code>{h(c.supplier_service)}</code>" if c else "Country not found."
    )


@router.message(Command("togglecountry"))
async def cmd_toggle(message: Message, command: CommandObject):
    a = _args(command)
    if len(a) != 1:
        await message.answer("Usage: /togglecountry CODE")
        return
    c = await admin_svc.toggle_country(a[0])
    if c is None:
        await message.answer("Country not found.")
        return
    await message.answer(f"{c.name} is now {'enabled ✅' if c.enabled else 'disabled ⛔'}")


@router.message(Command("addcountry"))
async def cmd_addcountry(message: Message, command: CommandObject):
    a = _args(command)
    price = parse_amount(a[3]) if len(a) >= 5 else None
    if price is None or len(a[0]) != 2 or not a[0].isalpha():
        await message.answer(
            "Usage: /addcountry CODE DIAL SUPPLIER_ID PRICE NAME\n"
            "e.g. <code>/addcountry BD +880 60 30 Bangladesh</code>\n"
            "SUPPLIER_ID is the supplier's country number for that country."
        )
        return
    c = await admin_svc.upsert_country(a[0], a[1], a[2], price, " ".join(a[4:]))
    await message.answer(f"✅ Saved {flag(c.code)} {h(c.name)} {c.dial_code} at {money(c.price)}")


@router.message(Command("order"))
async def cmd_order(message: Message, command: CommandObject):
    a = _args(command)
    if not a or not a[0].isdigit():
        await message.answer("Usage: /order ID")
        return
    found = await admin_svc.find_order(int(a[0]))
    if found is None:
        await message.answer("Order not found.")
        return
    o, u = found
    await message.answer(
        f"📦 <b>Order #{o.id}</b>\n"
        f"User: <code>{o.user_id}</code> {display_name(u.first_name, u.username) if u else ''}\n"
        f"{h(o.service)} · {h(o.country_name)} · {money(o.price)}\n"
        f"Number: <code>{h(phone(o.phone))}</code>\n"
        f"Status: {o.status}\n"
        f"OTP: <code>{h(o.otp or '-')}</code>\n"
        f"Supplier order: <code>{h(o.supplier_order_id or '-')}</code>\n"
        f"Created: {local_time(o.created_at)}\n"
        f"Refunded: {local_time(o.refunded_at) if o.refunded_at else 'no'}\n"
        f"Note: {h(o.fail_reason or '-')}"
    )


# ---------- settings ----------


@router.message(Command("settings"))
async def cmd_settings(message: Message):
    lines = [
        f"<b>{k}</b> = <code>{h(store_settings.get(k) or '-')}</code>\n   <i>{h(desc)}</i>"
        for k, desc in store_settings.EDITABLE_KEYS.items()
    ]
    qr = "set" if store_settings.get("upi_qr_file_id") else "auto-generated"
    await message.answer("⚙️ <b>Settings</b>\n\n" + "\n".join(lines) + f"\n\n<b>QR</b>: {qr}\n\nChange: /set KEY VALUE")


@router.message(Command("set"))
async def cmd_set(message: Message, command: CommandObject):
    parts = (command.args or "").split(maxsplit=1)
    if not parts or parts[0] not in store_settings.EDITABLE_KEYS:
        await message.answer("Usage: /set KEY VALUE\nKeys: " + ", ".join(store_settings.EDITABLE_KEYS))
        return
    key, value = parts[0], parts[1] if len(parts) > 1 else ""
    try:
        value = store_settings.validate(key, value)
    except ValueError as exc:
        await message.answer(f"❗ {h(exc)}")
        return
    await store_settings.set_value(key, value)
    await message.answer(f"✅ <b>{key}</b> = <code>{h(value or '(empty)')}</code>")


@router.message(Command("setqr"))
async def cmd_setqr(message: Message, command: CommandObject):
    if (command.args or "").strip().lower() == "off":
        await store_settings.set_value("upi_qr_file_id", "")
        await message.answer("✅ Custom QR removed. A QR with the amount will be generated automatically.")
        return
    src = message.reply_to_message
    if src is None or not src.photo:
        await message.answer("Reply to a QR code photo with /setqr  (or /setqr off)")
        return
    await store_settings.set_value("upi_qr_file_id", src.photo[-1].file_id)
    await message.answer("✅ QR saved. It will be shown on the deposit screen.")
