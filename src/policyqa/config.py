"""Settings, read from environment variables (and a local .env file if present).

Usage:
    from policyqa.config import get_settings
    settings = get_settings()
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://policyqa:policyqa@localhost:5433/policyqa"
    manifest_path: Path = Path("corpus/manifest.yaml")
    data_dir: Path = Path("data")
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # Must match the vector(...) width in migrations/001_init.sql.
    embedding_dim: int = 384
    # Where fastembed keeps the model. The Docker build fills this so runtime needs no network.
    embedding_cache_dir: Path = Path(".cache/fastembed")
    log_level: str = "INFO"
    # Which retrieval stages to run (see policyqa.retrieval.retrieve.MODES).
    retrieval_mode: str = "hybrid"
    # How many passages are handed to the model as context for an answer.
    context_passages: int = 8


@lru_cache
def get_settings() -> Settings:
    """One Settings object per process. Tests call get_settings.cache_clear()."""
    return Settings()
