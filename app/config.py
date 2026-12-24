"""Application settings from environment variables, and the tuning values that are not worth configuring."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Fixed because the stored vectors and the vector(384) column depend on them.
EMBEDDING_MODEL = 'intfloat/multilingual-e5-small'
EMBEDDING_MAX_TOKENS = 512

LLM_TEMPERATURE = 0  # Steady tool choices and wording. Reasoning models such as gpt-5 do not accept this setting.
SEARCH_CANDIDATES = 20  # Taken from each of vector and keyword search before merging.
SEARCH_RESULTS = 5  # Schemes shown to the model per search.
SEARCH_TEXT_LIMIT = 600  # Characters of each long text in a search result. Details are never shortened.
# Added to a scheme's relevance, so local schemes move up a little but cannot displace a much better match.
LEVEL_BONUS = {'zilla_parishad': 0.05, 'mahamandal': 0.033, 'state': 0.017, 'central': 0.0, 'unknown': 0.0}
MAX_DETAIL_SCHEMES = 3  # Schemes per details request.
MAX_TOOL_ROUNDS = 4  # Tool rounds per message before the model must answer.
HISTORY_MESSAGES = 12  # Earlier messages sent to the model.
MAX_MESSAGE_LENGTH = 2000  # Characters in one user message.
MAX_REMEMBERED_SCHEMES = 50  # Schemes per session that later replies may still cite.


class DatabaseSettings(BaseSettings):
    """All that the migration, loader and embedding commands need."""

    model_config = SettingsConfigDict(env_file='.env', extra='ignore', hide_input_in_errors=True)
    database_url: SecretStr = Field(min_length=1)

    @property
    def sqlalchemy_url(self) -> str:
        """The connection URL, always using the Psycopg 3 driver."""
        return 'postgresql+psycopg://' + self._url_without_scheme

    @property
    def psycopg_url(self) -> str:
        """The same URL for direct Psycopg use, without SQLAlchemy's driver name."""
        return 'postgresql://' + self._url_without_scheme

    @property
    def _url_without_scheme(self) -> str:
        return self.database_url.get_secret_value().partition('://')[2]


class Settings(DatabaseSettings):
    """Everything the chatbot needs. Validated once at startup."""

    azure_openai_endpoint: HttpUrl
    azure_openai_api_key: SecretStr = Field(min_length=1)
    azure_openai_deployment_name: str = Field(min_length=1)
    azure_openai_api_version: str = Field(min_length=1)
    max_retries: int = Field(3, ge=1, le=10)
    llm_timeout_seconds: float = Field(30, gt=0)
    request_timeout_seconds: float = Field(90, gt=0)
    database_pool_size: int = Field(5, ge=1)
    api_host: str = '127.0.0.1'
    api_port: int = Field(8000, ge=1, le=65535)
    cors_origins: str = ''
    log_level: Literal['DEBUG', 'INFO', 'WARNING', 'ERROR'] = 'INFO'

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(',') if origin.strip()]


@lru_cache
def database_settings() -> DatabaseSettings:
    return DatabaseSettings()


@lru_cache
def settings() -> Settings:
    return Settings()
