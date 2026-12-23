"""Safely move the scheme database to the current schema: check, back up, migrate, verify, roll back."""

import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pgvector.sqlalchemy  # noqa: F401  Lets SQLAlchemy recognize the vector column type.
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from pydantic import ValidationError
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.config import database_settings
from app.database.connection import engine

ROOT = Path(__file__).resolve().parents[2]
TABLES = ('schemes', 'scheme_sources', 'scheme_translations')
BASELINE, HEAD = '0001', '0002'
# Columns whose values the migration rewrites on purpose. Everything else must stay identical.
REWRITTEN = {
    'schemes': {'categories', 'beneficiary_types', 'benefit_types', 'application_details', 'implementing_district',
                'schema_version', 'last_verified_at'},
    'scheme_sources': {'source_type', 'source_metadata', 'common_scheme_id'},
    'scheme_translations': {'search_vector'},
}
# Each query counts bad rows and must return 0.
CHECKS_BEFORE = {
    'schemes without an English source':
        "SELECT count(*) FROM schemes s WHERE NOT EXISTS (SELECT 1 FROM scheme_sources x "
        "WHERE x.scheme_id = s.id AND x.language_code = 'en')",
    'schemes without English text':
        "SELECT count(*) FROM schemes s WHERE NOT EXISTS (SELECT 1 FROM scheme_translations t "
        "WHERE t.scheme_id = s.id AND t.language_code = 'en')",
    'translations linked to another scheme\'s source':
        'SELECT count(*) FROM scheme_translations t JOIN scheme_sources x ON x.id = t.source_id '
        'WHERE x.scheme_id <> t.scheme_id',
    'schemes with an unexpected status':
        "SELECT count(*) FROM schemes WHERE scheme_status NOT IN ('active','inactive','archived','unknown') "
        "OR application_status NOT IN ('open','closed','upcoming','unknown') "
        "OR review_status NOT IN ('pending_review','approved','rejected')",
    'sources with an unexpected status':
        "SELECT count(*) FROM scheme_sources WHERE verification_status NOT IN ('pending','verified','failed')",
    'translations with an unexpected status':
        "SELECT count(*) FROM scheme_translations "
        "WHERE translation_status NOT IN ('pending_review','approved','rejected')",
}
CHECKS_AFTER = {
    **CHECKS_BEFORE,
    'districts not copied from the source':
        "SELECT count(*) FROM schemes s WHERE implementing_district IS NULL AND EXISTS (SELECT 1 FROM scheme_sources x "
        "WHERE x.scheme_id = s.id AND x.language_code = 'en' AND trim(x.source_content ->> 'district') <> '')",
    'schemes still using extracted_urls': "SELECT count(*) FROM schemes WHERE application_details ? 'extracted_urls'",
    'original URLs missing from links':
        "SELECT count(*) FROM backup_0002_schemes b JOIN schemes s USING (id) "
        "CROSS JOIN LATERAL jsonb_array_elements_text(b.application_details -> 'extracted_urls') AS url "
        "WHERE NOT jsonb_path_query_array(s.application_details, '$.links[*].url') ? url",
    'schemes whose labels disappeared':
        'SELECT count(*) FROM backup_0002_schemes b JOIN schemes s USING (id) '
        'WHERE (cardinality(b.categories) > 0) <> (cardinality(s.categories) > 0) '
        'OR (cardinality(b.beneficiary_types) > 0) <> (cardinality(s.beneficiary_types) > 0) '
        'OR (cardinality(b.benefit_types) > 0) <> (cardinality(s.benefit_types) > 0)',
    'JSON null values left': 'SELECT count(*) FROM schemes WHERE ' + ' OR '.join(
        f"{column} = 'null'::jsonb" for column in (
            'geographical_coverage', 'eligibility_rules', 'exclusion_rules', 'preference_rules',
            'benefit_details', 'required_documents', 'application_details', 'review_notes')),
    'translations without a search vector':
        'SELECT count(*) FROM scheme_translations WHERE search_vector IS NULL',
}
SUMMARY = {
    'schemes with an implementing district': 'SELECT count(implementing_district) FROM schemes',
    'sources with a common scheme ID': 'SELECT count(common_scheme_id) FROM scheme_sources',
    'sources without a common scheme ID': 'SELECT count(*) - count(common_scheme_id) FROM scheme_sources',
    'links marked failed':
        "SELECT count(*) FROM schemes, jsonb_path_query(application_details, '$.links[*] ? (@.status == \"failed\")')",
}


class MigrationError(RuntimeError):
    pass


def revision(conn) -> str | None:
    return MigrationContext.configure(conn).get_current_revision()


def run_checks(conn, checks: dict[str, str]) -> None:
    problems = {name: count for name, query in checks.items() if (count := conn.execute(text(query)).scalar_one())}
    if problems:
        raise MigrationError('Validation failed: ' + '; '.join(f'{name}: {n}' for name, n in problems.items()))
    print(f'  {len(checks)} validation checks passed')


def snapshot(conn) -> dict:
    """Row count and a checksum of every column that must not change, per table."""
    result = {}
    for table in TABLES:
        columns = sorted(c['name'] for c in inspect(conn).get_columns(table) if c['name'] not in REWRITTEN[table])
        # JSON null and SQL NULL mean the same here; the migration replaces the first with the second.
        values = ', '.join(f"nullif({column}::text, 'null')" for column in columns)
        result[table] = tuple(conn.execute(text(
            f"SELECT count(*), md5(coalesce(string_agg(md5(ROW({values})::text), '' ORDER BY id), '')) FROM {table}"
        )).one())
    return result


def check_before(conn) -> None:
    missing = [table for table in TABLES if not inspect(conn).has_table(table)]
    if missing:
        raise MigrationError(f'Missing tables: {", ".join(missing)}. Is DATABASE_URL the right database?')
    print('Before:', ', '.join(f'{table} {count}' for table, (count, _) in snapshot(conn).items()))
    run_checks(conn, CHECKS_BEFORE)


def verify(conn) -> None:
    if revision(conn) != HEAD:
        raise MigrationError(f'Database is at revision {revision(conn)}, expected {HEAD}')
    print('After:', ', '.join(f'{table} {count}' for table, (count, _) in snapshot(conn).items()))
    run_checks(conn, CHECKS_AFTER)
    for name, query in SUMMARY.items():
        print(f'  {name}: {conn.execute(text(query)).scalar_one()}')


def migrate(conn, target: str) -> None:
    """Run Alembic on this connection and prove that untouched columns kept their values."""
    conn.execute(text("SET LOCAL lock_timeout = '10s'"))  # Fail instead of waiting behind another session.
    conn.execute(text(f'LOCK TABLE {", ".join(TABLES)} IN ACCESS EXCLUSIVE MODE'))
    before = snapshot(conn)
    config = Config(ROOT / 'alembic.ini')
    config.attributes['connection'] = conn
    (command.upgrade if target == HEAD else command.downgrade)(config, target)
    if snapshot(conn) != before:
        raise MigrationError('Existing data changed unexpectedly')
    print('  row counts and untouched columns are identical')


def find_tool(name: str, folder: Path | None) -> str:
    """Find a PostgreSQL program in the given folder, on PATH, or in the default Windows location."""
    installed = sorted(
        Path('C:/Program Files/PostgreSQL').glob(f'*/bin/{name}.exe'),
        key=lambda path: int(path.parts[-3]) if path.parts[-3].isdigit() else 0,
    )
    found = shutil.which(name, path=str(folder)) if folder else shutil.which(name) or (installed and str(installed[-1]))
    if not found:
        raise MigrationError(f'{name} not found; pass --pg-bin with the PostgreSQL bin folder')
    return found


def back_up(folder: Path, pg_bin: Path | None) -> Path:
    """Dump the whole database and confirm that the file can be read back."""
    pg_dump, pg_restore = find_tool('pg_dump', pg_bin), find_tool('pg_restore', pg_bin)
    url = make_url(database_settings().sqlalchemy_url)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{url.database}_{datetime.now():%Y%m%d_%H%M%S}.dump'
    # The password goes through the environment so it never appears in the process list.
    env = {**os.environ, 'PGPASSWORD': url.password or ''}
    if 'sslmode' in url.query:
        env['PGSSLMODE'] = url.query['sslmode']
    dump = [pg_dump, '--format=custom', '--file', str(path), '--host', url.host or 'localhost',
            '--port', str(url.port or 5432), '--dbname', url.database]
    if url.username:
        dump += ['--username', url.username]
    for args in (dump, [pg_restore, '--list', str(path)]):
        result = subprocess.run(args, env=env, capture_output=True, text=True, errors='replace')
        if result.returncode:
            path.unlink(missing_ok=True)
            raise MigrationError(f'Backup failed: {result.stderr.strip()}')
    print(f'Backup saved: {path}')
    return path


def upgrade(dry_run: bool, folder: Path, pg_bin: Path | None) -> None:
    with engine().connect() as conn:
        if revision(conn) == HEAD:
            print('Already up to date; nothing to change.')
            verify(conn)
            return
        check_before(conn)
    if not dry_run:
        back_up(folder, pg_bin)
    with engine().connect() as conn, conn.begin() as transaction:
        migrate(conn, HEAD)
        verify(conn)  # Runs before the commit, so any failure undoes everything.
        if dry_run:
            transaction.rollback()
            print('Dry run succeeded. All changes were rolled back.')
            return
    print('Migration committed.')


def rollback(folder: Path, pg_bin: Path | None) -> None:
    with engine().connect() as conn:
        if revision(conn) != HEAD:
            raise MigrationError('The migration is not applied; there is nothing to roll back')
    back_up(folder, pg_bin)
    with engine().begin() as conn:
        migrate(conn, BASELINE)
    print('Rolled back to the original schema.')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check', 'upgrade', 'verify', 'rollback'])
    parser.add_argument('--dry-run', action='store_true', help='with upgrade: run and validate, then undo everything')
    parser.add_argument('--yes', action='store_true', help='required for rollback')
    parser.add_argument('--backup-dir', type=Path, default=ROOT / 'backups')
    parser.add_argument('--pg-bin', type=Path, help='folder holding pg_dump and pg_restore')
    args = parser.parse_args(argv)
    if args.action == 'rollback' and not args.yes:
        parser.error('rollback discards the new columns and later edits to rewritten ones; add --yes to confirm')
    if args.dry_run and args.action != 'upgrade':
        parser.error('--dry-run only works with upgrade')
    try:
        if args.action == 'upgrade':
            upgrade(args.dry_run, args.backup_dir, args.pg_bin)
        elif args.action == 'rollback':
            rollback(args.backup_dir, args.pg_bin)
        else:
            with engine().connect() as conn:
                (check_before if args.action == 'check' else verify)(conn)
    except MigrationError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1
    except ValidationError:
        print('ERROR: DATABASE_URL is missing or invalid; see .env.example', file=sys.stderr)
        return 1
    except SQLAlchemyError as exc:
        print(f'ERROR: PostgreSQL refused the operation; nothing was changed.\n{getattr(exc, "orig", exc)}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
