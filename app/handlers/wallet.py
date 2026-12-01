import io
import logging
from decimal import Decimal
from urllib.parse import quote

import segno
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from app import keyboards as kb
from app import texts
from app.db.models import User
from app.handlers.common import notify_admins, show
from app.services import deposits, store_settings, users
from app.utils import money, parse_amount

log = logging.getLogger(__name__)
router = Router(name="wallet")


class DepositFlow(StatesGroup):
    amount = State()
    txn_id = State()


async def _wallet_text(user_id: int) -> str:
    user = await users.get(user_id)
    st = await users.stats(user_id)
    recent = await deposits.recent_for_user(user_id)
    return texts.wallet(user, st.total_deposited, st.total_spent, recent)


@router.callback_query(kb.Nav.filter(F.to == "wallet"))
async def nav_wallet(cb: CallbackQuery, user: User, state: FSMContext):
    await state.clear()
    await show(cb, await _wallet_text(user.id), kb.wallet())
    await cb.answer()


@router.message(Command("wallet"))
async def cmd_wallet(message: Message, user: User, state: FSMContext):
    await state.clear()
    await message.answer(await _wallet_text(user.id), reply_markup=kb.wallet())


@router.callback_query(kb.Nav.filter(F.to == "deposit"))
async def nav_deposit(cb: CallbackQuery, state: FSMContext):
    if not store_settings.get("upi_id"):
        await cb.answer("Deposits are not available yet. Please contact support.", show_alert=True)
        return
    await state.set_state(DepositFlow.amount)
    await show(cb, texts.deposit_ask_amount(), kb.cancel_deposit())
    await cb.answer()


def _upi_qr(amount: Decimal, note: str) -> bytes:
    upi_id = store_settings.get("upi_id")
    name = store_settings.get("upi_name") or store_settings.get("store_name")
    uri = (
        f"upi://pay?pa={quote(upi_id, safe='@')}&pn={quote(name)}"
        f"&am={amount:.2f}&cu=INR&tn={quote(note)}"
    )
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="png", scale=8, border=3)
    return buf.getvalue()


@router.message(DepositFlow.amount, F.text)
async def deposit_amount(message: Message, state: FSMContext, user: User):
    amount = parse_amount(message.text)
    lo, hi = store_settings.get_decimal("min_deposit"), store_settings.get_decimal("max_deposit")
    if amount is None or amount < lo or (hi > 0 and amount > hi):
        await message.answer(
            f"❗ Send a valid amount between {money(lo)} and {money(hi)}.", reply_markup=kb.cancel_deposit()
        )
        return
    await state.update_data(amount=str(amount))
    await state.set_state(DepositFlow.txn_id)
    caption = texts.deposit_pay(amount)
    qr_file_id = store_settings.get("upi_qr_file_id")
    try:
        if qr_file_id:
            await message.answer_photo(qr_file_id, caption=caption, reply_markup=kb.cancel_deposit())
        else:
            png = _upi_qr(amount, f"Deposit {user.id}")
            await message.answer_photo(
                BufferedInputFile(png, "upi.png"), caption=caption, reply_markup=kb.cancel_deposit()
            )
    except Exception:  # never block a deposit because of the QR image
        log.exception("QR send failed")
        await message.answer(caption, reply_markup=kb.cancel_deposit())


@router.message(DepositFlow.txn_id, F.text)
async def deposit_txn(message: Message, state: FSMContext, user: User):
    data = await state.get_data()
    amount = Decimal(data.get("amount", "0"))
    try:
        dep = await deposits.create(user.id, amount, message.text)
    except deposits.DepositError as exc:
        await message.answer(f"❗ {texts.h(str(exc))}", reply_markup=kb.cancel_deposit())
        return
    await state.clear()
    await message.answer(texts.deposit_submitted(dep), reply_markup=kb.done_home())
    await notify_admins(message.bot, texts.deposit_admin(dep, user), kb.deposit_review(dep.id))


@router.message(DepositFlow.amount)
@router.message(DepositFlow.txn_id)
async def deposit_wrong_input(message: Message):
    await message.answer("Please send the information as a text message.", reply_markup=kb.cancel_deposit())
