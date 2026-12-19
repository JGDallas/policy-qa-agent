from pathlib import Path

from policyqa.config import Settings


def test_defaults():
    settings = Settings(_env_file=None)
    assert settings.embedding_dim == 384
    assert settings.manifest_path == Path("corpus/manifest.yaml")
    assert settings.retrieval_mode == "vector+rewrite"
    assert settings.context_passages == 8


def test_environment_overrides_defaults(monkeypatch):
    monkeypatch.setenv("DATA_DIR", "/tmp/elsewhere")
    monkeypatch.setenv("EMBEDDING_DIM", "768")
    settings = Settings(_env_file=None)
    assert settings.data_dir == Path("/tmp/elsewhere")
    assert settings.embedding_dim == 768
