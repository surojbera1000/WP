from aiogram import Router
from aiogram.types import CallbackQuery, Message

from app import keyboards as kb

router = Router(name="fallback")


@router.message()
async def any_message(message: Message):
    await message.answer("Choose a service below to continue.", reply_markup=kb.main_menu())


@router.callback_query()
async def any_callback(cb: CallbackQuery):
    await cb.answer("This button has expired. Send /start", show_alert=False)
