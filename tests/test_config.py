from pathlib import Path

import pytest

from policyqa.config import Settings


def test_defaults():
    settings = Settings(_env_file=None)
    assert settings.embedding_dim == 384
    assert settings.manifest_path == Path("corpus/manifest.yaml")
    assert settings.retrieval_mode == "vector+rewrite"
    assert settings.context_passages == 12
    assert settings.own_documents_dir == ""  # off


def test_environment_overrides_defaults(monkeypatch):
    monkeypatch.setenv("DATA_DIR", "/tmp/elsewhere")
    monkeypatch.setenv("EMBEDDING_DIM", "768")
    settings = Settings(_env_file=None)
    assert settings.data_dir == Path("/tmp/elsewhere")
    assert settings.embedding_dim == 768


def test_week_3_defaults():
    settings = Settings(_env_file=None)
    assert settings.answer_model == "claude-opus-5-6"
    assert settings.judge_model == "claude-opus-5-5"
    assert settings.retrieval_candidates == 50
    assert settings.model_prices["claude-opus-5-5"] == (4.0, 20.0)
    assert settings.model_prices["claude-opus-5-6"] == (4.0, 20.0)
    assert set(settings.model_prices) == {
        "claude-opus-5-5",
        "claude-opus-5-6",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
    }


def test_retrieval_candidates_can_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("RETRIEVAL_CANDIDATES", "200")
    assert Settings(_env_file=None).retrieval_candidates == 200


def test_access_tokens_default_to_empty_and_come_from_the_environment(monkeypatch):
    assert Settings(_env_file=None).access_tokens == ""
    monkeypatch.setenv("ACCESS_TOKENS", "{}")
    assert Settings(_env_file=None).access_tokens == "{}"


@pytest.mark.parametrize("name", ["answer_model", "questions_per_day", "access_tokens"])
def test_a_blank_setting_is_the_default(monkeypatch, name):
    """Compose hands a blank line of the .env file over as a blank value."""
    monkeypatch.setenv(name.upper(), "")
    assert getattr(Settings(_env_file=None), name) == Settings.model_fields[name].default
