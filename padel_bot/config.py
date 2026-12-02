from functools import lru_cache
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from padel_bot.reservio.models import Venue

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    bot_token: SecretStr
    cache_ttl_seconds: int = 60
    log_level: str = "INFO"
    venues_file: Path = ROOT / "venues.yaml"
    reservio_api_url: str = "https://api.reservio.com"
    stats_db_path: Path = ROOT / "data" / "stats.sqlite3"
    # Secret key for hashing user ids in stats. Keep it out of the database: openssl rand -hex 32
    stats_salt: SecretStr | None = None
    # Telegram user ids allowed to use /stats, comma separated in env: ADMIN_IDS=123,456
    admin_ids: Annotated[list[int], NoDecode] = []
    # Background polling of Reservio for subscriptions to freed courts.
    monitor_enabled: bool = True
    # At least a minute: each cycle sends a request per court service to Reservio.
    monitor_interval_seconds: Annotated[int, Field(ge=60)] = 600
    # A group that gets every freed court of one club on the nearest play days (today and
    # tomorrow by default). Unset: no group feed. Chat ids of groups are negative.
    group_feed_chat_id: int | None = None
    group_feed_venue: str = "grand_padel"
    group_feed_days: Annotated[int, Field(ge=1, le=7)] = 2
    # Topic of a forum group to post the feed to: the number after "_" in a web.telegram.org
    # topic link. Unset: the General topic (or the chat itself in a group without topics).
    group_feed_thread_id: int | None = None

    @field_validator("admin_ids", mode="before")
    @classmethod
    def _split_admin_ids(cls, value: object) -> object:
        if isinstance(value, str):
            return [int(part) for part in value.replace(" ", "").split(",") if part]
        return value


class VenuesFile(BaseModel):
    venues: list[Venue]


def load_venues(path: Path) -> list[Venue]:
    with path.open() as f:
        return VenuesFile.model_validate(yaml.safe_load(f)).venues


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
