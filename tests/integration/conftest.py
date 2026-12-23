"""These tests need TEST_DATABASE_URL: an EMPTY throwaway database with pgvector. Skipped otherwise."""

import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.database.migrate import ROOT

URL = os.environ.get('TEST_DATABASE_URL')


@pytest.fixture
def conn():
    """A migrated schema inside a transaction that is always undone."""
    if not URL:
        pytest.skip('TEST_DATABASE_URL is not set')
    engine = create_engine(URL.replace('postgresql://', 'postgresql+psycopg://', 1))
    with engine.connect() as connection:
        transaction = connection.begin()
        assert not connection.execute(text("SELECT to_regclass('schemes')")).scalar(), 'use an empty database'
        config = Config(ROOT / 'alembic.ini')
        config.attributes['connection'] = connection
        command.upgrade(config, 'head')
        yield connection
        transaction.rollback()
    engine.dispose()
