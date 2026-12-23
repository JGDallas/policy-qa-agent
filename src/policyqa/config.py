"""Settings, read from environment variables (and a local .env file if present).

Usage:
    from policyqa.config import get_settings
    settings = get_settings()
"""

from functools import lru_cache
from pathlib import Path

from pydantic import NonNegativeInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # A blank setting counts as one that is not there.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    database_url: str = "postgresql://policyqa:policyqa@localhost:5433/policyqa"
    manifest_path: Path = Path("corpus/manifest.yaml")
    data_dir: Path = Path("data")
    # A folder with an organisation's own policy files; see policyqa.ingest.own. Empty: none.
    own_documents_dir: str = ""
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # Must match the vector(...) width in migrations/001_init.sql.
    embedding_dim: int = 384
    # Where fastembed keeps the model. The Docker build fills this so runtime needs no network.
    embedding_cache_dir: Path = Path(".cache/fastembed")
    log_level: str = "INFO"
    # JSON mapping each token's sha256 hash to a user and role; see policyqa.access.
    access_tokens: str = ""
    # How long audit_log rows are kept; `make audit-prune` deletes older ones.
    audit_retention_days: int = 90
    # How many questions the service takes in a day from one person, and from everyone together
    # (policyqa.limits). 0 turns a limit off. The second also limits the spending: a question costs
    # about 7 cents on average, so 200 are about $14.
    questions_per_person_day: NonNegativeInt = 50
    questions_per_day: NonNegativeInt = 200
    # Which retrieval stages to run (see policyqa.retrieval.retrieve.MODES).
    retrieval_mode: str = "vector+rewrite"
    # How many passages are handed to the model as context for an answer.
    context_passages: int = 12
    # Also hand over the next passage of the section each of those comes from, and for the best
    # three the one before.
    follow_passages: bool = True
    # Also hand over the rest of up to this many short policies that several of those come from, so
    # that both sides of a policy that contradicts itself are read. 0 turns it off.
    whole_policies: int = 2
    # Unset is fine: the Anthropic SDK then looks for credentials itself.
    anthropic_api_key: SecretStr | None = None
    answer_model: str = "claude-opus-5-6"
    rewrite_model: str = "claude-opus-5-5"
    answer_effort: str = "medium"
    # Cross-encoder that re-reads question and passage together to re-order candidates.
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    # The model that grades answers in the eval (week 3).
    judge_model: str = "claude-opus-5-5"
    # How many results each search contributes before fusion and re-ranking narrow them down.
    retrieval_candidates: int = 50
    # Dollars per million (input, output) tokens. Anthropic's published prices as read on
    # 2026-12-20 (claude-opus-5-6: 2026-12-22); re-check them before quoting a bill.
    model_prices: dict[str, tuple[float, float]] = {
        "claude-opus-5-6": (4.0, 20.0),
        "claude-opus-5-5": (4.0, 20.0),
        "claude-sonnet-5-5": (2.0, 10.0),
        "claude-haiku-5-5": (0.10, 0.50),
    }


@lru_cache
def get_settings() -> Settings:
    """One Settings object per process. Tests call get_settings.cache_clear()."""
    return Settings()
