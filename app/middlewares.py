import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.services import users


class UserMiddleware(BaseMiddleware):
    """Registers/updates the user, blocks banned users and injects `user` + `is_new_user`."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user is None or tg_user.is_bot:
            return await handler(event, data)
        if isinstance(event, Message) and event.chat.type != "private":
            return None  # the store works in private chats only
        user, created = await users.get_or_create(tg_user.id, tg_user.first_name, tg_user.username)
        if user.is_banned:
            if isinstance(event, CallbackQuery):
                await event.answer("🚫 You are banned from using this bot.", show_alert=True)
            elif isinstance(event, Message):
                await event.answer("🚫 You are banned from using this bot.")
            return None
        data["user"] = user
        data["is_new_user"] = created
        return await handler(event, data)


class ThrottleMiddleware(BaseMiddleware):
    """Ignores button taps that come faster than `rate` seconds per user."""

    def __init__(self, rate: float = 0.6):
        self.rate = rate
        self._last: dict[int, float] = {}

    async def __call__(self, handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user is not None and isinstance(event, CallbackQuery):
            now = time.monotonic()
            if now - self._last.get(tg_user.id, 0) < self.rate:
                await event.answer("Please wait…")
                return None
            self._last[tg_user.id] = now
            if len(self._last) > 50_000:
                self._last.clear()
        return await handler(event, data)
