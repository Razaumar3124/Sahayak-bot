import pytest
from pydantic import ValidationError

from app.config import Settings

REQUIRED = {
    'DATABASE_URL': 'postgres://user:secret@db.example:5432/name',
    'AZURE_OPENAI_ENDPOINT': 'https://unit-test.openai.azure.com/', 'AZURE_OPENAI_API_KEY': 'dummy',
    'AZURE_OPENAI_DEPLOYMENT_NAME': 'gpt-4o-mini', 'AZURE_OPENAI_API_VERSION': '2025-01-01-preview',
}


@pytest.fixture
def env(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


def load() -> Settings:
    return Settings(_env_file=None)  # Never read a real .env in tests.


def test_defaults_and_urls(env):
    config = load()
    assert config.max_retries == 3 and config.allowed_origins == []
    assert config.sqlalchemy_url == 'postgresql+psycopg://user:secret@db.example:5432/name'
    assert config.psycopg_url == 'postgresql://user:secret@db.example:5432/name'
    assert 'secret' not in repr(config) and 'dummy' not in repr(config)


@pytest.mark.parametrize('name', REQUIRED)
@pytest.mark.parametrize('value', [None, ''])
def test_required_variables(env, name, value):
    env.delenv(name) if value is None else env.setenv(name, value)
    with pytest.raises(ValidationError, match=name.lower()):
        load()


def test_invalid_values_are_not_repeated(env):
    env.setenv('MAX_RETRIES', 'private-text')
    env.setenv('AZURE_OPENAI_ENDPOINT', 'not-a-url')
    with pytest.raises(ValidationError) as error:
        load()
    assert error.value.error_count() == 2 and 'private-text' not in str(error.value)


def test_origins_are_split(env):
    env.setenv('CORS_ORIGINS', 'https://a.example, https://b.example')
    assert load().allowed_origins == ['https://a.example', 'https://b.example']
