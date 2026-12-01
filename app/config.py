from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: str
    admin_ids: Annotated[list[int], NoDecode] = Field(default_factory=list)

    database_url: str = "sqlite+aiosqlite:///data/bot.db"

    store_name: str = "NUMBER STORE"
    support_username: str = ""
    channel_username: str = ""
    digital_products_url: str = ""
    timezone: str = "Asia/Kolkata"

    otp_window_minutes: int = 20
    cancel_lock_minutes: int = 2
    otp_poll_seconds: int = 5

    supplier: Literal["none", "fake", "smsactivate", "burstotp"] = "none"
    supplier_api_url: str = ""
    supplier_api_key: str = ""
    supplier_max_price: str = ""
    supplier_server_id: int | None = None
    fake_otp_delay_seconds: int = 30

    @field_validator("admin_ids", mode="before")
    @classmethod
    def _split_ids(cls, v):
        if isinstance(v, str):
            return [int(x) for x in v.replace(" ", "").split(",") if x]
        return v

    @field_validator("supplier_server_id", mode="before")
    @classmethod
    def _blank_to_none(cls, v):
        # An empty value in .env (SUPPLIER_SERVER_ID=) means "use the random pool".
        if v is None or (isinstance(v, str) and v.strip() == ""):
            return None
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
