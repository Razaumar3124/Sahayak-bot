"""Prepare the scheme tables for search and Marathi.

Everything runs in one transaction. Old values of every removed or rewritten column are copied to
`backup_0002_schemes` and `backup_0002_sources` first, and `downgrade` restores them from there.
"""

import csv
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from app.utils.labels import normalize_labels
from app.utils.links import build_links

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

COMMON_IDS = Path(__file__).parent.parent / 'data' / 'common_scheme_ids.csv'
LABEL_COLUMNS = ('categories', 'beneficiary_types', 'benefit_types')
JSON_COLUMNS = (
    'geographical_coverage', 'eligibility_rules', 'exclusion_rules', 'preference_rules',
    'benefit_details', 'required_documents', 'application_details', 'review_notes',
)
CHECKS = (
    ('schemes', 'scheme_status', ('active', 'inactive', 'archived', 'unknown')),
    ('schemes', 'application_status', ('open', 'closed', 'upcoming', 'unknown')),
    ('schemes', 'review_status', ('pending_review', 'approved', 'rejected')),
    ('scheme_sources', 'verification_status', ('pending', 'verified', 'failed')),
    ('scheme_translations', 'translation_status', ('pending_review', 'approved', 'rejected')),
)
WEIGHTED_TEXT = (
    "setweight(to_tsvector('{0}'::regconfig, coalesce(scheme_name, '')), 'A') || "
    "setweight(to_tsvector('{0}'::regconfig, coalesce(authority_name, '') || ' ' || coalesce(search_text, '')), 'B') || "
    "setweight(to_tsvector('{0}'::regconfig, coalesce(summary, '') || ' ' || coalesce(description, '')), 'C')"
)


def has_column(table: str, column: str) -> bool:
    return column in {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    if not has_column('schemes', 'schema_version'):
        return  # Already applied; never overwrite the backup tables with migrated values.
    back_up_old_values()
    add_columns()
    fill_new_columns()
    clean_scheme_values()
    generate_search_vector()
    remove_columns()
    for table, column, values in CHECKS:
        allowed = ','.join(f"'{value}'" for value in values)
        op.create_check_constraint(f'{table}_{column}_check', table, f'{column} IN ({allowed})')


def back_up_old_values():
    changed = ', '.join((*LABEL_COLUMNS, *JSON_COLUMNS))
    op.execute(
        f'CREATE TABLE backup_0002_schemes AS SELECT id, {changed}, schema_version, last_verified_at FROM schemes'
    )
    op.execute('CREATE TABLE backup_0002_sources AS SELECT id, source_type, source_metadata FROM scheme_sources')
    for table in ('backup_0002_schemes', 'backup_0002_sources'):
        op.create_primary_key(f'{table}_pkey', table, ['id'])


def add_columns():
    op.add_column('schemes', sa.Column('implementing_district', sa.Text))
    op.add_column('scheme_sources', sa.Column('common_scheme_id', sa.Text))
    op.create_index('ix_schemes_implementing_district', 'schemes', ['implementing_district'])
    op.create_index('ix_scheme_sources_common_scheme_id', 'scheme_sources', ['common_scheme_id'])


def fill_new_columns():
    op.execute("""
        UPDATE schemes SET implementing_district = source.district
        FROM (
            SELECT DISTINCT ON (scheme_id) scheme_id, trim(source_content ->> 'district') AS district
            FROM scheme_sources
            WHERE language_code = 'en' AND trim(source_content ->> 'district') <> ''
            ORDER BY scheme_id, id
        ) AS source
        WHERE source.scheme_id = schemes.id
    """)
    # The IDs were never stored. This file was built from the raw CSVs, using only rows whose hash
    # equals the stored `input_hash`.
    with COMMON_IDS.open(encoding='utf-8', newline='') as handle:
        rows = list(csv.DictReader(handle))
    op.get_bind().execute(
        sa.text('UPDATE scheme_sources SET common_scheme_id = :common_scheme_id WHERE source_key = :source_key'), rows
    )


def clean_scheme_values():
    bind = op.get_bind()
    for column in JSON_COLUMNS:
        op.execute(f"UPDATE schemes SET {column} = NULL WHERE {column} = 'null'::jsonb")

    # DISTINCT ON picks the main English source: the first one loaded for the scheme.
    rows = bind.execute(sa.text(f"""
        SELECT DISTINCT ON (schemes.id) schemes.id, {', '.join(LABEL_COLUMNS)}, application_details,
               source_content, source_url
        FROM schemes LEFT JOIN scheme_sources ON scheme_id = schemes.id AND language_code = 'en'
        ORDER BY schemes.id, scheme_sources.id
    """)).mappings().all()
    updates = [
        {
            'scheme_id': row['id'],
            'details': with_links(row['application_details'], row['source_content'] or {}, row['source_url']),
            **{column: normalize_labels(column, row[column]) for column in LABEL_COLUMNS},
        }
        for row in rows
    ]
    if updates:
        assignments = ', '.join(f'{column} = :{column}' for column in LABEL_COLUMNS)
        statement = sa.text(
            f'UPDATE schemes SET application_details = :details, {assignments} WHERE id = :scheme_id'
        ).bindparams(
            sa.bindparam('details', type_=JSONB(none_as_null=True)),
            *(sa.bindparam(column, type_=ARRAY(sa.Text)) for column in LABEL_COLUMNS),
        )
        bind.execute(statement, updates)


def with_links(details: dict | None, source_content: dict, source_url: str | None) -> dict | None:
    """Replace `extracted_urls` with labelled links, keeping any stored URL the source no longer explains."""
    if details is None:
        return None
    details = dict(details)
    links = build_links(source_content, source_url)
    known = {link['url'] for link in links}
    for url in details.pop('extracted_urls', None) or []:
        if url not in known:
            known.add(url)
            links.append({'label': None, 'url': url, 'status': 'unchecked'})
    details['links'] = links
    return details


def generate_search_vector():
    """PostgreSQL cannot turn an existing column into a generated one, so the empty column is replaced."""
    op.drop_column('scheme_translations', 'search_vector')  # Also drops its index.
    op.execute(f"""
        ALTER TABLE scheme_translations ADD COLUMN search_vector TSVECTOR GENERATED ALWAYS AS (
            CASE WHEN language_code = 'en' THEN {WEIGHTED_TEXT.format('english')}
            ELSE {WEIGHTED_TEXT.format('simple')} END
        ) STORED
    """)
    op.execute('CREATE INDEX ix_translation_search ON scheme_translations USING gin (search_vector)')


def remove_columns():
    op.drop_column('schemes', 'schema_version')
    op.drop_column('schemes', 'last_verified_at')
    op.drop_column('scheme_sources', 'source_type')
    op.drop_column('scheme_sources', 'source_metadata')


def downgrade():
    if has_column('schemes', 'schema_version'):
        return
    for table, column, _ in CHECKS:
        op.drop_constraint(f'{table}_{column}_check', table)

    op.add_column('schemes', sa.Column('schema_version', sa.Integer, nullable=False, server_default='2'))
    op.add_column('schemes', sa.Column('last_verified_at', sa.DateTime(timezone=True)))
    op.add_column('scheme_sources', sa.Column('source_type', sa.Text))
    op.add_column('scheme_sources', sa.Column('source_metadata', JSONB))

    # Schemes added after the migration have no backup; give them the old link format.
    op.execute("""
        UPDATE schemes SET application_details = (application_details - 'links') || jsonb_build_object(
            'extracted_urls', jsonb_path_query_array(application_details, '$.links[*].url'))
        WHERE application_details ? 'links' AND id NOT IN (SELECT id FROM backup_0002_schemes)
    """)
    restored = (*LABEL_COLUMNS, *JSON_COLUMNS, 'schema_version', 'last_verified_at')
    assignments = ', '.join(f'{column} = old.{column}' for column in restored)
    op.execute(f'UPDATE schemes SET {assignments} FROM backup_0002_schemes AS old WHERE old.id = schemes.id')
    op.execute("""
        UPDATE scheme_sources SET source_type = old.source_type, source_metadata = old.source_metadata
        FROM backup_0002_sources AS old WHERE old.id = scheme_sources.id
    """)
    op.execute("""
        UPDATE scheme_sources SET source_metadata = jsonb_build_object('file', split_part(source_key, ':', 1))
        WHERE source_metadata IS NULL
    """)
    op.alter_column('scheme_sources', 'source_metadata', nullable=False)

    op.drop_column('scheme_translations', 'search_vector')
    op.execute('ALTER TABLE scheme_translations ADD COLUMN search_vector TSVECTOR')
    op.execute('CREATE INDEX ix_translation_search ON scheme_translations USING gin (search_vector)')
    op.drop_column('schemes', 'implementing_district')
    op.drop_column('scheme_sources', 'common_scheme_id')
    op.drop_table('backup_0002_schemes')
    op.drop_table('backup_0002_sources')
