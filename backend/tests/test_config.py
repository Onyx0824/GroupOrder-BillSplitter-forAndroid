import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings


def test_settings_load_without_env_file() -> None:
    settings = get_settings()
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.ai_cache_enabled is True


def test_vision_settings_have_safe_local_defaults(monkeypatch) -> None:
    for name in (
        "OLLAMA_BASE_URL",
        "VISION_MODEL",
        "MENU_IMPORT_MAX_MB",
        "MENU_IMPORT_MAX_PIXELS",
        "VISION_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.ollama_base_url == "http://127.0.0.1:11434"
    assert settings.vision_model == "qwen3-vl:8b-instruct"
    assert settings.menu_import_max_mb == 10
    assert settings.menu_import_max_pixels == 25_000_000
    assert settings.vision_timeout_seconds == 90.0


def test_vision_settings_can_be_overridden_from_environment(monkeypatch) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama.internal:11434")
    monkeypatch.setenv("VISION_MODEL", "custom-vision")
    monkeypatch.setenv("MENU_IMPORT_MAX_MB", "7")
    monkeypatch.setenv("MENU_IMPORT_MAX_PIXELS", "12000000")
    monkeypatch.setenv("VISION_TIMEOUT_SECONDS", "45.5")

    settings = Settings(_env_file=None)

    assert settings.ollama_base_url == "http://ollama.internal:11434"
    assert settings.vision_model == "custom-vision"
    assert settings.menu_import_max_mb == 7
    assert settings.menu_import_max_pixels == 12_000_000
    assert settings.vision_timeout_seconds == 45.5


def test_line_ordering_settings_have_safe_defaults(monkeypatch) -> None:
    for name in (
        "LINE_BOT_BASIC_ID",
        "LINE_PUBLIC_BASE_URL",
        "ORDER_INTENT_MODEL",
        "ORDER_INTENT_TIMEOUT_SECONDS",
        "LINE_WORKER_POLL_SECONDS",
        "LINE_EVENT_RETENTION_DAYS",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.line_bot_basic_id is None
    assert settings.line_public_base_url is None
    assert settings.order_intent_model == "qwen3-vl:8b-instruct"
    assert settings.order_intent_timeout_seconds == 45.0
    assert settings.line_worker_poll_seconds == 1.0
    assert settings.line_event_retention_days == 7


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("order_intent_timeout_seconds", 0),
        ("line_worker_poll_seconds", -0.1),
        ("line_event_retention_days", 0),
    ],
)
def test_line_ordering_settings_reject_non_positive_values(
    field: str, value: float
) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})
