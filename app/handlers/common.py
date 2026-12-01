import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import BaseFilter
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, TelegramObject

from app import keyboards as kb
from app import texts
from app.config import get_settings
from app.db.models import Order, OrderStatus

log = logging.getLogger(__name__)


class IsAdmin(BaseFilter):
    async def __call__(self, event: TelegramObject, event_from_user=None) -> bool:
        return event_from_user is not None and event_from_user.id in get_settings().admin_ids


async def show(cb: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> Message:
    """Edit the current message in place; fall back to a new message (e.g. when it is a photo)."""
    msg = cb.message
    if isinstance(msg, Message) and msg.text is not None:
        try:
            return await msg.edit_text(text, reply_markup=markup)
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc):
                return msg
            log.debug("edit failed, sending new message: %s", exc)
    if isinstance(msg, Message):
        try:
            await msg.delete()
        except TelegramBadRequest:
            pass
    return await cb.bot.send_message(cb.from_user.id, text, reply_markup=markup)


async def safe_send(bot: Bot, chat_id: int, text: str, markup: InlineKeyboardMarkup | None = None) -> bool:
    try:
        await bot.send_message(chat_id, text, reply_markup=markup)
        return True
    except (TelegramForbiddenError, TelegramBadRequest) as exc:
        log.info("cannot message %s: %s", chat_id, exc)
        return False


async def notify_admins(bot: Bot, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    for admin_id in get_settings().admin_ids:
        await safe_send(bot, admin_id, text, markup)


async def push_order_update(bot: Bot, order: Order) -> None:
    """Called by background jobs when an order finishes: update the order card and notify the user."""
    completed = order.status == OrderStatus.COMPLETED
    finished_kb = kb.order_completed(order) if completed else kb.order_done(order.country_id, order.phone)
    if order.chat_id and order.message_id:
        try:
            await bot.edit_message_text(
                texts.order(order),
                chat_id=order.chat_id,
                message_id=order.message_id,
                reply_markup=finished_kb,
            )
        except TelegramBadRequest:
            pass
    if completed:
        text = texts.otp_arrived(order)
    elif order.status == OrderStatus.EXPIRED:
        text = texts.order_refunded(order, "expired (no OTP)")
    else:
        text = texts.order_refunded(order, "was cancelled by the supplier")
    await safe_send(bot, order.user_id, text, finished_kb)
