import pytest
from pydantic import ValidationError

from padel_bot.config import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("CHAT_ID", "THREAD_ID", "EXTRA_CHATS"):
        monkeypatch.delenv(f"GROUP_FEED_{name}", raising=False)


def settings() -> Settings:
    return Settings(_env_file=None, bot_token="x")  # type: ignore[call-arg]


def test_group_feeds_merge_the_main_group_and_extra_ones(monkeypatch):
    assert settings().group_feeds == {}
    monkeypatch.setenv("GROUP_FEED_EXTRA_CHATS", "")
    assert settings().group_feeds == {}

    monkeypatch.setenv("GROUP_FEED_EXTRA_CHATS", "-200, -300_12")
    assert settings().group_feeds == {-200: None, -300: 12}

    monkeypatch.setenv("GROUP_FEED_CHAT_ID", "-100")
    monkeypatch.setenv("GROUP_FEED_THREAD_ID", "308")
    assert settings().group_feeds == {-100: 308, -200: None, -300: 12}


@pytest.mark.parametrize("value", ["200", "-200_x", "group"])
def test_bad_extra_chats_are_rejected(monkeypatch, value):
    monkeypatch.setenv("GROUP_FEED_EXTRA_CHATS", value)
    with pytest.raises(ValidationError):
        settings()
