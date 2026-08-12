import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


def _ids(name: str) -> set[int]:
    raw = os.getenv(name, "").replace(";", ",")
    return {int(x) for x in raw.split(",") if x.strip().lstrip("-").isdigit()}


@dataclass
class Config:
    bot_token: str = os.getenv("BOT_TOKEN", "")
    openrouter_api_key: str = os.getenv("OPENROUTER_API_KEY", "")
    openrouter_base_url: str = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")

    model_fast: str = os.getenv("MODEL_FAST", "x-ai/grok-4.3")
    model_smart: str = os.getenv("MODEL_SMART", "x-ai/grok-4.3")
    model_vision: str = os.getenv("MODEL_VISION", "x-ai/grok-4.3")
    reasoning_fast: str = os.getenv("REASONING_FAST", "none")
    reasoning_smart: str = os.getenv("REASONING_SMART", "medium")

    # недельные лимиты обращений к LLM (0 = без лимита). Админы не ограничены.
    limit_rec: int = int(os.getenv("LIMIT_REC_PER_WEEK", "1"))
    limit_import: int = int(os.getenv("LIMIT_IMPORT_PER_WEEK", "4"))
    limit_freetext: int = int(os.getenv("LIMIT_FREETEXT_PER_WEEK", "5"))
    limit_profile: int = int(os.getenv("LIMIT_PROFILE_PER_WEEK", "3"))

    auto_finish_minutes: int = int(os.getenv("AUTO_FINISH_MINUTES", "180"))

    app_title: str = os.getenv("APP_TITLE", "FitnessTrainerBot")
    app_url: str = os.getenv("APP_URL", "https://t.me")

    db_path: str = os.getenv("DB_PATH", "data/bot.db")
    profiles_dir: str = os.getenv("PROFILES_DIR", "data/profiles")

    admin_ids: set[int] = field(default_factory=lambda: _ids("ADMIN_IDS"))


config = Config()
