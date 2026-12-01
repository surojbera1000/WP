from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app import keyboards as kb
from app import texts
from app.db.models import User
from app.handlers.common import safe_send, show
from app.services import users
from app.utils import display_name

router = Router(name="start")


def _parse_referrer(args: str | None) -> int | None:
    if not args:
        return None
    raw = args.removeprefix("ref_")
    return int(raw) if raw.isdigit() else None


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, user: User, is_new_user: bool, state: FSMContext):
    await state.clear()
    referrer_id = _parse_referrer(command.args)
    if is_new_user and referrer_id and await users.set_referrer(user.id, referrer_id):
        await safe_send(
            message.bot,
            referrer_id,
            f"🎉 New referral joined: <b>{display_name(user.first_name, user.username)}</b>\n"
            "You will earn a bonus on every deposit they make.",
        )
    count = await users.referral_count(user.id)
    await message.answer(texts.welcome(user, count, is_new_user), reply_markup=kb.main_menu())


@router.callback_query(kb.Nav.filter(F.to == "main"))
async def nav_main(cb: CallbackQuery, user: User, state: FSMContext):
    await state.clear()
    fresh = await users.get(user.id)
    count = await users.referral_count(user.id)
    await show(cb, texts.welcome(fresh, count, False), kb.main_menu())
    await cb.answer()


@router.message(Command("menu"))
async def cmd_menu(message: Message, user: User, state: FSMContext):
    await state.clear()
    count = await users.referral_count(user.id)
    await message.answer(texts.welcome(user, count, False), reply_markup=kb.main_menu())
