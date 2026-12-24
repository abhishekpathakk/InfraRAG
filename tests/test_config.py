"""Settings rules that depend on the embedding provider."""

import pytest

from src.config import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("EMBEDDING_PROVIDER", "EMBEDDING_DIMENSION", "USE_MOCK_BEDROCK"):
        monkeypatch.delenv(name, raising=False)


def make(**values) -> Settings:
    return Settings(_env_file=None, **values)


def test_titan_gets_a_size_it_supports():
    assert make().EMBEDDING_DIMENSION == 384
    assert make(EMBEDDING_PROVIDER="bedrock", USE_MOCK_BEDROCK=False).EMBEDDING_DIMENSION == 1024
    assert make(EMBEDDING_PROVIDER="bedrock", USE_MOCK_BEDROCK=False, EMBEDDING_DIMENSION=512).EMBEDDING_DIMENSION == 512
    assert make(EMBEDDING_PROVIDER="bedrock", USE_MOCK_BEDROCK=True).EMBEDDING_DIMENSION == 384


def test_titan_rejects_the_local_size():
    with pytest.raises(ValueError, match="256, 512 or 1024"):
        make(EMBEDDING_PROVIDER="bedrock", USE_MOCK_BEDROCK=False, EMBEDDING_DIMENSION=384)
