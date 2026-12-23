import asyncio
import json
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import insert, select, update

from app.database.models import schemes, translations
from app.embeddings.generate import generate, outdated_rows
from app.ingestion.store import save_english
from app.retrieval.search import SearchFilters, search
from app.tools.toolset import Toolset
from tests.helpers import make_row, make_scheme, rules


class AsyncDatabase:
    """Lets async code use the test's own connection, so everything is undone afterwards."""

    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def connect(self):
        yield self

    async def execute(self, *args):
        return self._conn.execute(*args)


class SyncDatabase:
    def __init__(self, conn):
        self.connect = self.begin = lambda: self
        self._conn = conn

    def __enter__(self):
        return self._conn

    def __exit__(self, *_):
        return False


class FakeEmbedder:
    """Points texts about farming one way and everything else another way."""

    def embed_passages(self, texts):
        return [[1.0, 0.0] + [0.0] * 382 if 'farm' in text.lower() else [0.0, 1.0] + [0.0] * 382 for text in texts]

    async def embed_query(self, text):
        return self.embed_passages([text])[0]

    def too_long(self, text):
        return False


ADULT = rules(('all', [('applicant.age', 'gte', 18)]))


@pytest.fixture
def ids(conn, tmp_path):
    """Name -> ID of a few schemes with embeddings."""
    found = {}
    for number, (name, level, district, stored) in enumerate([
        ('Farm Pump Pune', 'zilla_parishad', 'Pune', ADULT), ('Farm Pump Latur', 'zilla_parishad', 'Latur', ADULT),
        ('Farm Loan', 'central', None, ADULT), ('Farm Loan ', 'state', None, ADULT),
        ('Farm Youth', 'mahamandal', None, rules(('all', [('applicant.age', 'lte', 25)]))),
        ('Farm Empty', 'state', None, None), ('Farm Old', 'state', None, ADULT), ('Student Award', 'state', None, ADULT),
    ]):
        row = make_row(tmp_path, f'set{number}', id=number, common=number, name=name.strip(), district=district or '')
        save_english(conn, row, make_scheme(row, government_level=level))
        scheme_id = conn.execute(select(schemes.c.id).order_by(schemes.c.id.desc()).limit(1)).scalar()
        conn.execute(update(schemes).where(schemes.c.id == scheme_id).values(
            eligibility_rules=stored, implementing_district=district,
            scheme_status='inactive' if name == 'Farm Old' else 'active',
        ))
        conn.execute(update(translations).where(translations.c.scheme_id == scheme_id).values(
            scheme_name=name.strip(), search_text='irrigation' if 'Pump' in name else 'money',
        ))
        found[name] = scheme_id
    generate(SyncDatabase(conn), FakeEmbedder(), report=lambda _: None)
    return found


def call(name, **args):
    return {'name': name, 'args': args, 'id': name}


def run_tools(conn, calls, profile=None, language='en'):
    results = asyncio.run(Toolset(AsyncDatabase(conn), FakeEmbedder()).run(calls, profile or {}, language))
    return [json.loads(message.content) for message in results.messages], results


def test_embeddings_follow_the_text(conn, ids):
    assert outdated_rows(conn) == []
    conn.execute(update(translations).where(translations.c.scheme_id == ids['Farm Loan']).values(summary='New'))
    assert len(outdated_rows(conn)) == 1
    assert generate(SyncDatabase(conn), FakeEmbedder(), report=lambda _: None) == 1


def test_search_filters_and_ranking(conn, ids):
    def find(query, **filters):
        rows = asyncio.run(search(AsyncDatabase(conn), FakeEmbedder(), query, SearchFilters(**filters)))
        return [row['id'] for row in rows]

    everything = find('farm irrigation')
    assert set(everything[:2]) == {ids['Farm Pump Pune'], ids['Farm Pump Latur']}  # Both searches agree on these.
    assert ids['Farm Old'] not in everything and ids['Farm Empty'] not in everything
    assert ids['Farm Pump Latur'] not in find('farm irrigation', district='Pune')
    assert find('farm', government_level='central') == [ids['Farm Loan']]
    assert find("'); DROP TABLE schemes; --")  # Treated as plain words.


def test_personalized_search_uses_facts_from_the_same_step(conn, ids):
    (searched, saved), results = run_tools(conn, [
        call('search_schemes', query='farm irrigation money', personalized=True),
        call('update_user_profile', facts=[{'name': 'age', 'value': '40'}, {'name': 'district', 'value': 'Poona'}]),
    ])
    assert saved == {'saved': True} and results.profile == {'age': 40, 'district': 'Pune'}
    found = searched['schemes']
    assert found[0]['id'] == ids['Farm Pump Pune'] and found[0]['eligibility'] == {'status': 'conditions_met'}
    assert ids['Farm Youth'] not in [scheme['id'] for scheme in found] and searched['removed_as_not_eligible'] == 1
    (loan,) = [scheme for scheme in found if scheme['name'] == 'Farm Loan']
    assert {loan['id'], loan['same_scheme_by'][0]['id']} == {ids['Farm Loan'], ids['Farm Loan ']}
    assert str(loan['same_scheme_by'][0]['id']) in results.schemes


def test_local_schemes_rank_last_without_a_district(conn, ids):
    (searched,), _ = run_tools(conn, [call('search_schemes', query='farm irrigation')])
    levels = [scheme['level'] for scheme in searched['schemes']]
    assert levels[0] == 'mahamandal' and levels[-1] == 'zilla_parishad' and 'note' in searched
    assert 'eligibility' not in searched['schemes'][0]


def test_details_return_only_requested_sections(conn, ids):
    (answer,), _ = run_tools(conn, [call('get_scheme_details', scheme_ids=[ids['Farm Youth'], 999999], sections=['eligibility'])], {'age': 40})
    assert answer['unknown_ids'] == [999999]
    (scheme,) = answer['schemes']
    assert scheme['eligibility']['criteria'] == 'age at most 25'
    assert scheme['eligibility']['user_check'] == {'status': 'not_eligible', 'reasons': ['age at most 25']}
    assert not {'benefits', 'documents', 'application'} & set(scheme)
    (answer,), _ = run_tools(conn, [call('get_scheme_details', scheme_ids=[ids['Farm Loan']], sections=['benefits', 'application'])])
    assert answer['schemes'][0]['benefits'] == 'not recorded'
    # The link that failed when it was checked is left out.
    assert [link['url'] for link in answer['schemes'][0]['application']['official_links']] == ['https://a.gov.in/g.pdf']


def test_marathi_text_is_used_when_present(conn, ids):
    conn.execute(insert(translations).values(
        scheme_id=ids['Farm Loan'], language_code='mr', scheme_name='शेती कर्ज', description='मराठी माहिती',
    ))
    wanted = call('get_scheme_details', scheme_ids=[ids['Farm Loan'], ids['Farm Youth']], sections=['overview'])
    (marathi,), _ = run_tools(conn, [wanted], language='mr')
    assert [scheme['name'] for scheme in marathi['schemes']] == ['शेती कर्ज', 'Farm Youth']
    (english,), _ = run_tools(conn, [wanted])
    assert english['schemes'][0]['name'] == 'Farm Loan'


def test_mistakes_are_explained_to_the_model(conn, ids):
    answers, results = run_tools(conn, [
        call('drop_tables'), call('get_scheme_details', scheme_ids=[1, 2, 3, 4], sections=['overview']),
        call('search_schemes', query='farm', district='Goa'),
        call('update_user_profile', facts=[{'name': 'age', 'value': 'old'}, {'name': 'gender', 'value': 'male'}]),
    ])
    assert all('error' in answer for answer in answers[:3])
    assert answers[3] == {'rejected': {'age': 'must be a number'}} and results.profile == {'gender': 'male'}
