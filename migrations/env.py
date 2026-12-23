"""Alembic entry point. Uses a connection passed by `app.database.migrate`, or opens one from DATABASE_URL."""

from alembic import context

from app.database.connection import engine
from app.database.models import metadata


def include_name(name, type_, parent_names):
    """Ignore tables this project does not define, such as LangGraph checkpoints and migration backups."""
    return type_ != 'table' or name in metadata.tables


def run(connection):
    context.configure(connection=connection, target_metadata=metadata, include_name=include_name)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise SystemExit('Offline SQL is not supported: the migration reads existing rows')

supplied = context.config.attributes.get('connection')
if supplied is not None:
    run(supplied)
else:
    with engine().connect() as conn:
        run(conn)
