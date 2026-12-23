import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text, update

from app.database.migrate import ROOT
from app.database.models import schemes, sources, translations
from app.ingestion.store import save_english, save_marathi
from tests.helpers import make_row, make_scheme

def one(conn, table):
    return conn.execute(select(table)).mappings().one()


def test_english_scheme_is_stored(conn, tmp_path):
    row = make_row(tmp_path, 'zilla_parishad', district='Pune')
    save_english(conn, row, make_scheme(row))
    scheme = one(conn, schemes)
    assert scheme['implementing_district'] == 'Pune'
    assert scheme['categories'] == ['awards'] and scheme['beneficiary_types'] == ['students', 'women']
    assert [link['status'] for link in scheme['application_details']['links']] == ['unchecked', 'failed']
    assert conn.execute(select(func.count()).where(schemes.c.eligibility_rules.is_(None))).scalar() == 1
    assert one(conn, sources)['common_scheme_id'] == 'zilla_parishad:7'
    found = select(func.count()).where(translations.c.search_vector.op('@@')(func.to_tsquery('english', 'loans')))
    assert conn.execute(found).scalar() == 1
    save_english(conn, row, make_scheme(row))
    assert conn.execute(select(func.count()).select_from(schemes)).scalar() == 1


def test_marathi_joins_english_and_keeps_review(conn, tmp_path):
    english = make_row(tmp_path)
    save_english(conn, english, make_scheme(english))
    conn.execute(update(schemes).values(review_status='approved'))
    before = one(conn, schemes)
    marathi = make_row(tmp_path, language='mr', id=99, name='योजना')
    save_marathi(conn, marathi, make_scheme(marathi, government_level='central'))
    assert one(conn, schemes) == before
    languages = conn.execute(select(translations.c.language_code).order_by('language_code')).scalars().all()
    assert languages == ['en', 'mr']
    other = make_row(tmp_path, language='mr', id=100, name='दुसरी')
    with pytest.raises(ValueError, match='already has'):
        save_marathi(conn, other, make_scheme(other))


def test_unsafe_marathi_matches_are_refused(conn, tmp_path):
    english = make_row(tmp_path, 'zilla_parishad')
    save_english(conn, english, make_scheme(english))
    marathi = make_row(tmp_path, 'zilla_parishad', 'mr', id=5)
    with pytest.raises(ValueError, match='confirmed'):
        save_marathi(conn, marathi, make_scheme(marathi))
    save_marathi(conn, marathi, make_scheme(marathi), english.key)
    unknown = make_row(tmp_path, language='mr', common=1234)
    with pytest.raises(ValueError, match='found 0'):
        save_marathi(conn, unknown, make_scheme(unknown))


def test_myscheme_page_must_agree_with_shared_id(conn, tmp_path):
    english = make_row(tmp_path, url='https://www.myscheme.gov.in/schemes/abc')
    save_english(conn, english, make_scheme(english))
    marathi = make_row(tmp_path, language='mr', url='https://www.myscheme.gov.in/mr/schemes/other')
    with pytest.raises(ValueError, match='Shared ID points to'):
        save_marathi(conn, marathi, make_scheme(marathi))


def test_changed_source_reopens_review_without_overwriting(conn, tmp_path):
    row = make_row(tmp_path)
    save_english(conn, row, make_scheme(row))
    conn.execute(update(schemes).values(review_status='approved'))
    changed = make_row(tmp_path, details='New text')
    save_english(conn, changed, make_scheme(changed, government_level='central'))
    scheme = one(conn, schemes)
    assert scheme['government_level'] == 'state' and scheme['review_status'] == 'pending_review'
    assert 'government_level' in scheme['review_notes']['conflicting_fields']


def test_rollback_keeps_rows_added_after_the_migration(conn, tmp_path):
    english = make_row(tmp_path)
    save_english(conn, english, make_scheme(english))
    marathi = make_row(tmp_path, language='mr', id=99)
    save_marathi(conn, marathi, make_scheme(marathi))
    config = Config(ROOT / 'alembic.ini')
    config.attributes['connection'] = conn
    command.downgrade(config, '0001')
    old = conn.execute(text('SELECT application_details, schema_version FROM schemes')).one()
    assert old.application_details['extracted_urls'] == ['https://a.gov.in/g.pdf', 'https://a.gov.in/f']
    assert 'links' not in old.application_details and old.schema_version == 2
    assert conn.execute(text('SELECT count(*) FROM scheme_translations')).scalar() == 2
    command.upgrade(config, 'head')
    assert len(one(conn, schemes)['application_details']['links']) == 2


def test_second_english_source_does_not_reset_review(conn, tmp_path):
    page = 'https://www.myscheme.gov.in/schemes/abc'
    first = make_row(tmp_path, url=page)
    save_english(conn, first, make_scheme(first))
    conn.execute(update(schemes).values(review_status='approved'))
    second = make_row(tmp_path, 'other', url=page)
    save_english(conn, second, make_scheme(second, government_level='central'))
    assert one(conn, schemes)['review_status'] == 'approved'
