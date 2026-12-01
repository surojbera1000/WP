from urllib.parse import quote

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app import keyboards as kb
from app import texts
from app.db.models import User
from app.handlers.common import show
from app.services import orders, store_settings, users

router = Router(name="account")


async def _profile(user_id: int) -> str:
    user = await users.get(user_id)
    st = await users.stats(user_id)
    refs = await users.referral_count(user_id)
    return texts.profile(user, st.orders_total, st.orders_completed, st.total_spent, refs)


async def _referral(cb_or_msg, user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    me = await cb_or_msg.bot.me()
    link = f"https://t.me/{me.username}?start=ref_{user_id}"
    user = await users.get(user_id)
    count = await users.referral_count(user_id)
    share_text = f"Get WhatsApp numbers instantly at {store_settings.get('store_name')}!"
    share = f"https://t.me/share/url?url={quote(link)}&text={quote(share_text)}"
    return texts.referral(link, count, user.referral_earnings), kb.referral(share)


@router.callback_query(kb.Nav.filter(F.to == "profile"))
async def nav_profile(cb: CallbackQuery, user: User, state: FSMContext):
    await state.clear()
    await show(cb, await _profile(user.id), kb.profile())
    await cb.answer()


@router.message(Command("profile"))
async def cmd_profile(message: Message, user: User, state: FSMContext):
    await state.clear()
    await message.answer(await _profile(user.id), reply_markup=kb.profile())


@router.callback_query(kb.Nav.filter(F.to == "orders"))
async def nav_orders(cb: CallbackQuery, user: User):
    items = await orders.recent_orders(user.id)
    await show(cb, texts.orders_list(items), InlineKeyboardMarkup(inline_keyboard=[[kb.back("profile")]]))
    await cb.answer()


@router.message(Command("orders"))
async def cmd_orders(message: Message, user: User):
    items = await orders.recent_orders(user.id)
    await message.answer(texts.orders_list(items), reply_markup=InlineKeyboardMarkup(inline_keyboard=[[kb.back()]]))


@router.callback_query(kb.Nav.filter(F.to == "ref"))
async def nav_referral(cb: CallbackQuery, user: User, state: FSMContext):
    await state.clear()
    text, markup = await _referral(cb, user.id)
    await show(cb, text, markup)
    await cb.answer()


@router.message(Command("referral"))
async def cmd_referral(message: Message, user: User):
    text, markup = await _referral(message, user.id)
    await message.answer(text, reply_markup=markup)


@router.callback_query(kb.Nav.filter(F.to == "support"))
async def nav_support(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await show(cb, texts.support(), kb.support())
    await cb.answer()


@router.message(Command("support"))
async def cmd_support(message: Message):
    await message.answer(texts.support(), reply_markup=kb.support())
