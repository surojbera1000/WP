import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, LinkPreviewOptions

from app.config import get_settings
from app.db.session import close_db, init_db
from app.handlers import build_router
from app.middlewares import ThrottleMiddleware, UserMiddleware
from app.services import store_settings
from app.suppliers import build_supplier
from app.worker import OrderWorker

log = logging.getLogger("app")


async def main() -> None:
    cfg = get_settings()
    if not cfg.admin_ids:
        log.warning("ADMIN_IDS is empty: nobody can approve deposits or use admin commands")

    await init_db(cfg.database_url)
    await store_settings.load()

    bot = Bot(
        cfg.bot_token,
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML, link_preview=LinkPreviewOptions(is_disabled=True)
        ),
    )
    supplier = build_supplier(cfg)

    dp = Dispatcher(storage=MemoryStorage())
    dp["supplier"] = supplier
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(UserMiddleware())
    dp.callback_query.outer_middleware(ThrottleMiddleware())
    dp.include_router(build_router())

    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Main menu"),
            BotCommand(command="wallet", description="Wallet & add funds"),
            BotCommand(command="orders", description="My orders"),
            BotCommand(command="profile", description="My profile"),
            BotCommand(command="referral", description="Referral program"),
            BotCommand(command="support", description="Support"),
        ]
    )

    worker = OrderWorker(bot, supplier)
    worker.start()
    me = await bot.me()
    log.info("Bot @%s started (supplier=%s)", me.username, supplier.name)
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await worker.stop()
        await supplier.close()
        await bot.session.close()
        await close_db()


def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    run()
