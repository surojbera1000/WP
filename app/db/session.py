import os
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.db.models import Base, Country

engine: AsyncEngine | None = None
Session: async_sessionmaker[AsyncSession] | None = None


def get_session() -> AsyncSession:
    if Session is None:
        raise RuntimeError("Database is not initialised")
    return Session()


async def init_db(database_url: str) -> None:
    global engine, Session
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database:
        os.makedirs(os.path.dirname(os.path.abspath(url.database)), exist_ok=True)
    engine = create_async_engine(database_url, pool_pre_ping=True)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await _seed()


async def close_db() -> None:
    if engine is not None:
        await engine.dispose()


async def _seed() -> None:
    """Insert default catalogue on first run: WhatsApp India at Rs 25."""
    async with get_session() as s:
        exists = await s.scalar(select(Country.id).where(Country.service == "whatsapp").limit(1))
        if exists:
            return
        s.add(
            Country(
                service="whatsapp",
                code="IN",
                name="India",
                dial_code="+91",
                # BurstOTP service name. For SMS-Activate style suppliers use "wa"/"22" instead.
                supplier_service="Whatsapp(NoGuarante)",
                supplier_country="0",
                price=Decimal("25"),
            )
        )
        await s.commit()
