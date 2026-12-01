from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """環境設定，對應 .env.example 的四個變數。全部給預設值，
    讓 Wave 1（不用 AI 功能）在沒有 .env 的情況下也能跑起來。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = (
        "postgresql+psycopg://postgres:devpassword@localhost:5433/grouporder"
    )
    ai_api_key: str | None = None
    ai_model: str | None = None
    ai_cache_enabled: bool = True
    line_channel_secret: str | None = None
    line_channel_access_token: str | None = None
    line_bot_basic_id: str | None = None
    line_public_base_url: str | None = None
    ollama_base_url: str = "http://127.0.0.1:11434"
    vision_model: str = "qwen3-vl:8b-instruct"
    order_intent_model: str = "qwen3-vl:8b-instruct"
    menu_import_max_mb: int = 10
    menu_import_max_pixels: int = 25_000_000
    vision_timeout_seconds: float = 90.0
    order_intent_timeout_seconds: float = Field(default=45.0, gt=0)
    line_worker_poll_seconds: float = Field(default=1.0, gt=0)
    line_event_retention_days: int = Field(default=7, gt=0)

    # 允許跨來源請求的前端網址（CORS）。預設是 Vite dev server 的兩種寫法——
    # localhost 與 127.0.0.1 在瀏覽器眼中是**不同來源**，兩個都要列，
    # 否則換一種方式開網頁就會被擋，而且錯誤訊息只會說「CORS 失敗」。
    # 部署時用環境變數 CORS_ORIGINS 覆蓋，格式是逗號分隔的字串
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
