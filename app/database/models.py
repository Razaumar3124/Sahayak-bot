"""Scheme tables. The schema itself is changed only through Alembic."""

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Computed,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR

metadata = MetaData()

LABEL_COLUMNS = ('categories', 'beneficiary_types', 'benefit_types')

_WEIGHTED_TEXT = (
    "setweight(to_tsvector('{0}'::regconfig, coalesce(scheme_name, '')), 'A') || "
    "setweight(to_tsvector('{0}'::regconfig, coalesce(authority_name, '') || ' ' || coalesce(search_text, '')), 'B') || "
    "setweight(to_tsvector('{0}'::regconfig, coalesce(summary, '') || ' ' || coalesce(description, '')), 'C')"
)
# PostgreSQL has no Marathi stemmer, so every language except English uses `simple`.
SEARCH_VECTOR_SQL = (
    f"CASE WHEN language_code = 'en' THEN {_WEIGHTED_TEXT.format('english')} "
    f"ELSE {_WEIGHTED_TEXT.format('simple')} END"
)


def pk():
    return Column('id', BigInteger, Identity(), primary_key=True)


def timestamps():
    return [
        Column('created_at', DateTime(timezone=True), server_default=func.now(), nullable=False),
        Column('updated_at', DateTime(timezone=True), server_default=func.now(), nullable=False),
    ]


def one_of(table: str, column: str, *values: str) -> CheckConstraint:
    allowed = ','.join(f"'{value}'" for value in values)
    return CheckConstraint(f'{column} IN ({allowed})', name=f'{table}_{column}_check')


schemes = Table(
    'schemes',
    metadata,
    pk(),
    Column('identity_key', Text, unique=True, nullable=False),
    Column('government_level', String(32), nullable=False),
    Column('authority_name', Text),
    # The Zilla Parishad running the scheme. Where applicants must live is in `geographical_coverage`.
    Column('implementing_district', Text),
    *[Column(n, ARRAY(Text), nullable=False) for n in (*LABEL_COLUMNS, 'tags')],
    *[
        Column(n, JSONB(none_as_null=True))
        for n in (
            'geographical_coverage',
            'eligibility_rules',
            'exclusion_rules',
            'preference_rules',
            'benefit_details',
            'required_documents',
            'application_details',
            'review_notes',
        )
    ],
    Column('scheme_status', String(20), nullable=False),
    Column('application_status', String(20), nullable=False),
    Column('review_status', String(32), nullable=False, server_default='pending_review'),
    *timestamps(),
    one_of('schemes', 'government_level', 'zilla_parishad', 'mahamandal', 'state', 'central', 'unknown'),
    one_of('schemes', 'scheme_status', 'active', 'inactive', 'archived', 'unknown'),
    one_of('schemes', 'application_status', 'open', 'closed', 'upcoming', 'unknown'),
    one_of('schemes', 'review_status', 'pending_review', 'approved', 'rejected'),
    Index('ix_scheme_level', 'government_level'),
    Index('ix_schemes_implementing_district', 'implementing_district'),
)

sources = Table(
    'scheme_sources',
    metadata,
    pk(),
    Column('scheme_id', BigInteger, ForeignKey('schemes.id', ondelete='CASCADE'), nullable=False, index=True),
    Column('source_key', Text, unique=True, nullable=False),
    # Shared by the English and Marathi sources of a scheme. Not unique: the raw files repeat a few IDs.
    Column('common_scheme_id', Text, index=True),
    Column('input_hash', Text, nullable=False),
    Column('language_code', String(2), nullable=False),
    Column('source_url', Text),
    Column('source_title', Text),
    Column('government_resolution_number', Text),
    Column('source_content', JSONB, nullable=False),
    Column('verification_status', String(32), nullable=False, server_default='pending'),
    Column('last_verified_at', DateTime(timezone=True)),
    *timestamps(),
    one_of('scheme_sources', 'language_code', 'en', 'mr'),
    one_of('scheme_sources', 'verification_status', 'pending', 'verified', 'failed'),
)

translations = Table(
    'scheme_translations',
    metadata,
    pk(),
    Column('scheme_id', BigInteger, ForeignKey('schemes.id', ondelete='CASCADE'), nullable=False),
    Column('source_id', BigInteger, ForeignKey('scheme_sources.id', ondelete='SET NULL'), index=True),
    Column('language_code', String(2), nullable=False),
    *[
        Column(n, Text)
        for n in (
            'scheme_name',
            'authority_name',
            'summary',
            'description',
            'beneficiary_description',
            'eligibility_description',
            'exclusion_description',
            'benefits_description',
            'documents_description',
            'application_instructions',
            'search_text',
            'embedding_model',
            'embedding_input_hash',
        )
    ],
    Column('search_vector', TSVECTOR, Computed(SEARCH_VECTOR_SQL, persisted=True)),
    Column('embedding', Vector(384)),
    Column('translation_status', String(32), nullable=False, server_default='pending_review'),
    *timestamps(),
    UniqueConstraint('scheme_id', 'language_code'),
    one_of('scheme_translations', 'language_code', 'en', 'mr'),
    one_of('scheme_translations', 'translation_status', 'pending_review', 'approved', 'rejected'),
    Index('ix_translation_search', 'search_vector', postgresql_using='gin'),
)
