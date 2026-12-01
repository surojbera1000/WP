from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup

from app import keyboards as kb
from app import texts
from app.db.models import OrderStatus, User
from app.handlers.common import show
from app.services import orders, users
from app.services.orders import CancelOutcome, PurchaseError
from app.suppliers import Supplier

router = Router(name="shop")

SERVICE = "whatsapp"


def _finished_kb(order):
    """Pick the right keyboard for an order that is no longer waiting."""
    if order.status == OrderStatus.WAITING_OTP:
        return kb.order_active(order)
    if order.status == OrderStatus.COMPLETED:
        return kb.order_completed(order)
    return kb.order_done(order.country_id)


@router.callback_query(kb.Nav.filter(F.to == "wa"))
async def nav_whatsapp(cb: CallbackQuery, user: User, state: FSMContext):
    await state.clear()
    items = await orders.list_countries(SERVICE)
    if not items:
        await show(cb, texts.no_countries(), InlineKeyboardMarkup(inline_keyboard=[[kb.back()]]))
    elif len(items) == 1:
        fresh = await users.get(user.id)
        await show(cb, texts.country_info(items[0], fresh.balance), kb.country_info(items[0].id))
    else:
        await show(cb, texts.countries_list(), kb.countries(items))
    await cb.answer()


@router.callback_query(kb.CountryCb.filter())
async def on_country(cb: CallbackQuery, callback_data: kb.CountryCb, user: User):
    country = await orders.get_country(callback_data.id)
    if country is None or not country.enabled:
        await cb.answer("This country is not available right now.", show_alert=True)
        return
    fresh = await users.get(user.id)
    await show(cb, texts.country_info(country, fresh.balance), kb.country_info(country.id))
    await cb.answer()


@router.callback_query(kb.BuyCb.filter())
async def on_buy(cb: CallbackQuery, callback_data: kb.BuyCb, user: User, supplier: Supplier):
    country = await orders.get_country(callback_data.id)
    if country is None or not country.enabled:
        await cb.answer("This country is not available right now.", show_alert=True)
        return
    fresh = await users.get(user.id)
    if fresh.balance < country.price:
        await cb.answer(
            f"Insufficient balance.\nPrice: {texts.money(country.price)}\n"
            f"Your balance: {texts.money(fresh.balance)}\n\nAdd funds from Wallet.",
            show_alert=True,
        )
        return
    if not supplier.available:
        await cb.answer("Out of stock right now. Please try again later.", show_alert=True)
        return

    await cb.answer("Processing…")
    await show(cb, f"⏳ Getting your {country.name} WhatsApp number…", None)
    try:
        order = await orders.purchase(user.id, country.id, supplier)
    except PurchaseError as exc:
        await show(
            cb,
            f"⚠️ <b>Purchase failed</b>\n\n{texts.h(exc.user_message)}",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [kb.btn("🔁 Try Again", kb.CountryCb(id=country.id), style=kb.BLUE)],
                    [kb.btn("💰 Wallet", kb.Nav(to="wallet"), style=kb.GREEN)],
                    [kb.back()],
                ]
            ),
        )
        return
    msg = await show(cb, texts.order(order), kb.order_active(order))
    await orders.set_message(order.id, msg.chat.id, msg.message_id)


@router.callback_query(kb.OrderCb.filter(F.action == "refresh"))
async def on_refresh(cb: CallbackQuery, callback_data: kb.OrderCb, user: User, supplier: Supplier):
    order = await orders.get(callback_data.id)
    if order is None or order.user_id != user.id:
        await cb.answer("Order not found.", show_alert=True)
        return
    res = await orders.check(order, supplier)
    order = res.order
    await show(cb, texts.order(order), _finished_kb(order))
    if order.status == OrderStatus.WAITING_OTP:
        await cb.answer("No OTP yet. It will appear automatically.")
    elif order.status == OrderStatus.COMPLETED:
        await cb.answer("✅ OTP received!")
    else:
        await cb.answer()


@router.callback_query(kb.OrderCb.filter(F.action == "cancel"))
async def on_cancel(cb: CallbackQuery, callback_data: kb.OrderCb, user: User, supplier: Supplier):
    res = await orders.cancel(callback_data.id, user.id, supplier)
    if res.outcome == CancelOutcome.TOO_EARLY:
        m, s = divmod(res.seconds_left, 60)
        await cb.answer(f"⏳ Cancel is available after the 2 minute lock.\nTry again in {m}m {s}s.", show_alert=True)
        return
    if res.outcome == CancelOutcome.FAILED:
        await cb.answer("Could not cancel right now. Please try again in a moment.", show_alert=True)
        return
    if res.order is None:
        await cb.answer("Order not found.", show_alert=True)
        return
    await show(cb, texts.order(res.order), _finished_kb(res.order))
    if res.outcome == CancelOutcome.REFUNDED:
        await cb.answer(f"Cancelled. {texts.money(res.order.price)} refunded to your wallet.", show_alert=True)
    elif res.outcome == CancelOutcome.OTP_RECEIVED:
        await cb.answer("OTP already received, the order cannot be cancelled.", show_alert=True)
    else:
        await cb.answer("This order is no longer active.")
