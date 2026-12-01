from aiogram import Router

from app.handlers import account, admin, fallback, shop, start, wallet


def build_router() -> Router:
    root = Router(name="root")
    # Order matters: fallback must stay last.
    root.include_routers(admin.router, start.router, shop.router, wallet.router, account.router, fallback.router)
    return root
