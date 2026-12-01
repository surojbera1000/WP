import asyncio

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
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

# Search animation tuning.
_MIN_FRAMES = 3       # show at least this many frames even if the API is instant
_MAX_FRAMES = 45      # stop editing after this many frames (~55s) and just wait
_FRAME_SECONDS = 1.1

# Users who tapped "Cancel Search" while a purchase was in flight.
_cancel_search: set[int] = set()


def _finished_kb(order):
    if order.status == OrderStatus.WAITING_OTP:
        return kb.order_active(order)
    if order.status == OrderStatus.COMPLETED:
        return kb.order_completed(order)
    return kb.order_done(order.country_id, order.phone)


def _back_to(country_count: int) -> str:
    # With a single country there is no list to go back to, so go home instead (avoids a loop).
    return "wa" if country_count > 1 else "main"


@router.callback_query(kb.Nav.filter(F.to == "wa"))
async def nav_whatsapp(cb: CallbackQuery, user: User, state: FSMContext):
    await state.clear()
    items = await orders.list_countries(SERVICE)
    if not items:
        await show(cb, texts.no_countries(), InlineKeyboardMarkup(inline_keyboard=[[kb.back()]]))
    elif len(items) == 1:
        fresh = await users.get(user.id)
        await show(cb, texts.country_info(items[0], fresh.balance), kb.country_info(items[0].id, "main"))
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
    count = len(await orders.list_countries(SERVICE))
    await show(cb, texts.country_info(country, fresh.balance), kb.country_info(country.id, _back_to(count)))
    await cb.answer()


@router.callback_query(kb.BuyCb.filter())
async def on_buy(cb: CallbackQuery, callback_data: kb.BuyCb, user: User, supplier: Supplier):
    country = await orders.get_country(callback_data.id)
    await _buy_flow(cb, user.id, country, supplier)


@router.callback_query(kb.OrderCb.filter(F.action == "next"))
async def on_next(cb: CallbackQuery, callback_data: kb.OrderCb, user: User, supplier: Supplier):
    """Skip the current number: cancel + refund it, then buy a fresh one for the same country."""
    current = await orders.get(callback_data.id)
    if current is None or current.user_id != user.id:
        await cb.answer("Order not found.", show_alert=True)
        return
    if current.status == OrderStatus.WAITING_OTP:
        res = await orders.cancel(current.id, user.id, supplier)
        if res.outcome == CancelOutcome.OTP_RECEIVED:
            await show(cb, texts.order(res.order), _finished_kb(res.order))
            await cb.answer("OTP already arrived on this number.", show_alert=True)
            return
    country = await orders.get_country(current.country_id)
    await _buy_flow(cb, user.id, country, supplier)


async def _buy_flow(cb: CallbackQuery, user_id: int, country, supplier: Supplier):
    if country is None or not country.enabled:
        await cb.answer("This country is not available right now.", show_alert=True)
        return
    fresh = await users.get(user_id)
    if fresh.balance < country.price:
        await cb.answer(
            f"❌ Not enough balance.\n\nPrice: {texts.money(country.price)}\n"
            f"Balance: {texts.money(fresh.balance)}\n\nAdd funds from 💰 Wallet.",
            show_alert=True,
        )
        return
    if not supplier.available:
        await cb.answer("😕 Out of stock right now. Please try again shortly.", show_alert=True)
        return

    await cb.answer("🔎 Searching…")
    order = await _animate_and_buy(cb, user_id, country, supplier)
    if order is None:
        return  # failure / cancelled screen already shown
    msg = cb.message
    await orders.set_message(order.id, msg.chat.id, msg.message_id)
    await show(cb, texts.order(order), kb.order_active(order))


@router.callback_query(kb.SearchCancel.filter())
async def on_cancel_search(cb: CallbackQuery, user: User):
    _cancel_search.add(user.id)
    await cb.answer("Cancelling the search…")


async def _animate_and_buy(cb, user_id, country, supplier):
    """Live 'searching' screen while the real order runs. Returns the order, or None if it
    failed or the user cancelled the search (the right screen is shown in both cases)."""
    _cancel_search.discard(user_id)
    task = asyncio.create_task(orders.purchase(user_id, country.id, supplier))
    await _safe_edit(cb, texts.searching(country, 0), kb.searching())
    frames = 0
    while not (task.done() and frames >= _MIN_FRAMES) and frames < _MAX_FRAMES:
        if user_id in _cancel_search and task.done():
            break
        await asyncio.sleep(_FRAME_SECONDS)
        frames += 1
        await _safe_edit(cb, texts.searching(country, frames), kb.searching())

    try:
        order = await task
    except PurchaseError as exc:
        _cancel_search.discard(user_id)
        await show(
            cb,
            f"⚠️ <b>Could not get a number</b>\n\n{texts.h(exc.user_message)}",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [kb.btn("🔁 Try Again", kb.CountryCb(id=country.id), style=kb.GREEN)],
                    [kb.btn("💰 Wallet", kb.Nav(to="wallet"), style=kb.BLUE)],
                    [kb.back()],
                ]
            ),
        )
        return None

    if user_id in _cancel_search:
        _cancel_search.discard(user_id)
        res = await orders.cancel(order.id, user_id, supplier)
        if res.outcome == CancelOutcome.REFUNDED:
            await show(
                cb,
                f"✅ <b>Search cancelled</b>\n\n{texts.money(order.price)} refunded to your wallet.",
                kb.order_done(country.id),
            )
            return None
        # OTP already arrived before we could cancel, or cancel failed: keep the order.
    return order


async def _safe_edit(cb, text, markup=None):
    try:
        await show(cb, text, markup)
    except (TelegramBadRequest, TelegramRetryAfter):
        pass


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
        await cb.answer("⏳ No OTP yet — it will appear automatically.")
    elif order.status == OrderStatus.COMPLETED:
        await cb.answer("✅ OTP received!")
    else:
        await cb.answer()


@router.callback_query(kb.OrderCb.filter(F.action == "cancel"))
async def on_cancel(cb: CallbackQuery, callback_data: kb.OrderCb, user: User, supplier: Supplier):
    res = await orders.cancel(callback_data.id, user.id, supplier)
    if res.outcome == CancelOutcome.FAILED:
        await cb.answer("Could not cancel right now. Please try again in a moment.", show_alert=True)
        return
    if res.order is None:
        await cb.answer("Order not found.", show_alert=True)
        return
    await show(cb, texts.order(res.order), _finished_kb(res.order))
    if res.outcome == CancelOutcome.REFUNDED:
        await cb.answer(f"✅ Cancelled. {texts.money(res.order.price)} refunded to your wallet.", show_alert=True)
    elif res.outcome == CancelOutcome.OTP_RECEIVED:
        await cb.answer("OTP already received — this order can't be cancelled.", show_alert=True)
    else:
        await cb.answer("This order is no longer active.")
