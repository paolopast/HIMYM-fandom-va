from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parents[2]
DOTENV_PATH = BASE_DIR / ".env"
if DOTENV_PATH.exists():
    load_dotenv(DOTENV_PATH, override=True)
else:
    load_dotenv()


class Settings(BaseSettings):
    google_api_key: str = Field(..., alias="GOOGLE_API_KEY")
    es_host: str = Field("http://localhost:9200", alias="ES_HOST")
    es_index: str = Field("himym_pages", alias="ES_INDEX")
    embedding_model: str = Field("models/embedding-001", alias="EMBED_MODEL")
    llm_model: str = Field("gemini-2.5-flash", alias="LLM_MODEL")
    data_dir: Path = Field(Path("backend/data"), alias="BACKEND_DATA_DIR")

    model_config = SettingsConfigDict(
        populate_by_name=True,
        env_file=str(DOTENV_PATH) if DOTENV_PATH.exists() else None,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def conversations_dir(self) -> Path:
        path = self.data_dir / "conversations"
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    data_dir_env = os.getenv("BACKEND_DATA_DIR")
    if data_dir_env:
        Path(data_dir_env).mkdir(parents=True, exist_ok=True)
    return Settings()
