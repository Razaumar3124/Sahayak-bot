"""Write validated records to the scheme tables."""

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.database.connection import engine
from app.database.models import LABEL_COLUMNS, schemes, sources, translations
from app.ingestion.reader import Row
from app.schemas.scheme import Scheme
from app.utils.labels import normalize_labels

# Datasets whose English-Marathi IDs sometimes join different schemes, so a person must confirm each pair.
REVIEWED_PAIRS_ONLY = {'zilla_parishad'}


def scheme_facts(row: Row, scheme: Scheme) -> dict:
    """Column values for `schemes`. Facts are stored once, taken from the English source."""
    data = scheme.model_dump(mode='json')
    facts = {
        name: data[name]
        for name in (
            'government_level',
            'authority_name',
            'categories',
            'beneficiary_types',
            'tags',
            'geographical_coverage',
            'eligibility_rules',
            'exclusion_rules',
            'preference_rules',
            'benefit_details',
            'required_documents',
            'scheme_status',
            'application_status',
        )
    }
    facts['benefit_types'] = sorted({b['benefit_type'] for b in data['benefit_details'] or []})
    for name in LABEL_COLUMNS:
        facts[name] = normalize_labels(name, facts[name])
    facts['implementing_district'] = row.source_content.get('district')

    application = dict(data['application_details'] or {'application_mode': 'unknown'})
    if not application.get('contact_email') and row.extracted_emails:
        application['contact_email'] = row.extracted_emails[0]
    application['application_url'] = row.source_content.get('apply_url') or row.source_content.get('application_url')
    application['links'] = row.links
    facts['application_details'] = application
    return facts


def _upsert_source(conn, row: Row, scheme_id: int) -> int:
    owner = conn.execute(select(sources.c.scheme_id).where(sources.c.source_key == row.key)).scalar_one_or_none()
    if owner is not None and owner != scheme_id:
        raise ValueError('Source already belongs to another scheme; reconcile it manually')
    values = dict(
        scheme_id=scheme_id,
        source_key=row.key,
        common_scheme_id=row.common_scheme_id,
        input_hash=row.fingerprint,
        language_code=row.language,
        source_url=row.scheme_url,
        source_title=row.scheme_name,
        government_resolution_number=row.gr_number,
        source_content=row.source_content,
        verification_status='pending',
    )
    return conn.execute(
        insert(sources)
        .values(**values)
        .on_conflict_do_update(index_elements=['source_key'], set_={**values, 'updated_at': func.now()})
        .returning(sources.c.id)
    ).scalar_one()


def _upsert_translation(conn, row: Row, scheme: Scheme, scheme_id: int, source_id: int) -> bool:
    """Write the text of one language. Returns False if a reviewed or competing translation was kept."""
    values = dict(
        scheme_id=scheme_id,
        source_id=source_id,
        language_code=row.language,
        **scheme.translation.model_dump(),
        # New text makes any earlier embedding wrong.
        embedding=None,
        embedding_model=None,
        embedding_input_hash=None,
        translation_status='pending_review',
    )
    statement = (
        insert(translations)
        .values(**values)
        .on_conflict_do_update(
            index_elements=['scheme_id', 'language_code'],
            set_={**values, 'updated_at': func.now()},
            where=(translations.c.translation_status == 'pending_review') & (translations.c.source_id == source_id),
        )
        .returning(translations.c.id)
    )
    return conn.execute(statement).scalar_one_or_none() is not None


def save_english(conn, row: Row, scheme: Scheme) -> None:
    """Create or update a scheme with its English source and text."""
    facts = scheme_facts(row, scheme)
    new_id = conn.execute(
        insert(schemes)
        .values(identity_key=row.identity, **facts, review_notes={'warnings': scheme.warnings})
        .on_conflict_do_nothing(index_elements=['identity_key'])
        .returning(schemes.c.id)
    ).scalar_one_or_none()
    existing = (
        conn.execute(select(schemes).where(schemes.c.identity_key == row.identity).with_for_update()).mappings().one()
    )
    scheme_id = existing['id']
    source_id = _upsert_source(conn, row, scheme_id)

    notes = dict(existing['review_notes'] or {})
    is_main_source = new_id is not None or notes.get('canonical_source_id') == source_id
    if is_main_source and existing['review_status'] == 'pending_review':
        changes = {**facts, 'review_notes': {'warnings': scheme.warnings, 'canonical_source_id': source_id}}
    else:
        # Never overwrite reviewed facts, or facts from another source. Record the difference instead.
        conflicts = {name for name, value in facts.items() if value != existing[name]}
        if not conflicts:
            changes = {}
        else:
            notes['conflicting_fields'] = sorted(conflicts | set(notes.get('conflicting_fields', [])))
            changes = {'review_notes': notes}
            if is_main_source:  # The source this review was based on has changed.
                changes['review_status'] = 'pending_review'
    if changes:
        conn.execute(update(schemes).where(schemes.c.id == scheme_id).values(**changes, updated_at=func.now()))
    _upsert_translation(conn, row, scheme, scheme_id, source_id)


def find_english_scheme(conn, row: Row, english_key: str | None = None) -> int:
    """Find the scheme a Marathi row belongs to. Raises ValueError unless there is exactly one safe match.

    `english_key` is the English `source_key` confirmed by a person, and overrides the shared ID.
    """
    query = select(sources.c.scheme_id, schemes.c.identity_key).join(schemes).where(sources.c.language_code == 'en')
    if english_key:
        query = query.where(sources.c.source_key == english_key)
    elif row.dataset in REVIEWED_PAIRS_ONLY:
        raise ValueError(f'{row.dataset} pairs must be confirmed in the mapping file')
    elif not row.common_scheme_id:
        raise ValueError('No common scheme ID; add the row to the mapping file')
    else:
        query = query.where(sources.c.common_scheme_id == row.common_scheme_id)
    matches = conn.execute(query.distinct()).all()
    if len(matches) != 1:
        raise ValueError(f'Expected one English scheme, found {len(matches)}')
    scheme_id, identity = matches[0]
    if not english_key and row.identity.startswith('myscheme:') and row.identity != identity:
        raise ValueError(f'Shared ID points to {identity}, but the page is {row.identity}')
    return scheme_id


def save_marathi(conn, row: Row, scheme: Scheme, english_key: str | None = None) -> None:
    """Add Marathi source and text to an existing scheme. Never changes the scheme's facts or review status."""
    scheme_id = find_english_scheme(conn, row, english_key)
    source_id = _upsert_source(conn, row, scheme_id)
    if not _upsert_translation(conn, row, scheme, scheme_id, source_id):
        raise ValueError('The scheme already has a reviewed or different Marathi translation')


def save(row: Row, scheme: Scheme, english_key: str | None = None) -> None:
    """Write one record in its own transaction, so a failure leaves nothing half-saved."""
    with engine().begin() as conn:
        if row.language == 'en':
            save_english(conn, row, scheme)
        else:
            save_marathi(conn, row, scheme, english_key)
