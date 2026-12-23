"""Database engines, the conversation pool and the schema check."""

from functools import lru_cache

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import create_engine, inspect
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import Settings, database_settings

CONNECT_TIMEOUT = 10
_OPTIONS = {
    'pool_pre_ping': True,
    'connect_args': {'connect_timeout': CONNECT_TIMEOUT},
    'hide_parameters': True,
}


@lru_cache
def engine():
    """Synchronous engine for the command-line tools."""
    return create_engine(database_settings().sqlalchemy_url, **_OPTIONS)


def create_api_engine(config: Settings) -> AsyncEngine:
    """Asynchronous engine for the API. Create once and dispose at shutdown."""
    return create_async_engine(
        config.sqlalchemy_url, pool_size=config.database_pool_size, max_overflow=0, pool_timeout=CONNECT_TIMEOUT, **_OPTIONS
    )


def create_conversation_pool(config: Settings) -> AsyncConnectionPool:
    """Pool for LangGraph's checkpointer, which needs autocommit and dictionary rows."""
    return AsyncConnectionPool(
        config.psycopg_url,
        min_size=1,
        max_size=config.database_pool_size,
        timeout=CONNECT_TIMEOUT,
        open=False,
        check=AsyncConnectionPool.check_connection,
        kwargs={
            'autocommit': True, 'prepare_threshold': 0, 'row_factory': dict_row, 'connect_timeout': CONNECT_TIMEOUT,
        },
    )


def check_schema(conn) -> None:
    """Refuse to use a database that has not been migrated."""
    inspector = inspect(conn)
    if not inspector.has_table('schemes') or 'implementing_district' not in {
        column['name'] for column in inspector.get_columns('schemes')
    }:
        raise RuntimeError('Database schema is not up to date; run the migration first')
