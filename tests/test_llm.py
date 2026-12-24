from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from policyqa import llm
from policyqa.config import get_settings


@pytest.fixture(autouse=True)
def fresh_client(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    get_settings.cache_clear()
    llm.get_client.cache_clear()
    yield
    get_settings.cache_clear()
    llm.get_client.cache_clear()


def test_uses_the_configured_key(monkeypatch):
    monkeypatch.setattr(llm, "get_settings", lambda: _settings("sk-test-key"))
    assert llm.get_client().api_key == "sk-test-key"


@pytest.mark.parametrize("key", [None, "", "   "])
def test_blank_key_lets_the_sdk_resolve_credentials(monkeypatch, key):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-from-env")
    monkeypatch.setattr(llm, "get_settings", lambda: _settings(key))
    assert llm.get_client().api_key == "sk-from-env"


@pytest.mark.parametrize("key", ["sk-test-key", None])
def test_a_call_that_is_never_answered_is_given_up_on(monkeypatch, key):
    """By default the SDK waits ten minutes, three times over. That a service cannot be reached at
    all shows much sooner."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-from-env")
    monkeypatch.setattr(llm, "get_settings", lambda: _settings(key))
    timeout = llm.get_client().timeout
    assert 20 < timeout.read <= 120  # the longest of 872 answers took 19 seconds
    assert timeout.connect <= 5


def test_one_client_per_process(monkeypatch):
    monkeypatch.setattr(llm, "get_settings", lambda: _settings("sk-test-key"))
    assert llm.get_client() is llm.get_client()


def _settings(key):
    return SimpleNamespace(anthropic_api_key=None if key is None else SecretStr(key))
