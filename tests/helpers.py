"""Sample data and stand-ins for tests."""

from app.ingestion.reader import read_rows
from app.schemas.scheme import Scheme


# Settings with dummy values, so tests never read a real .env.
SETTINGS = {
    '_env_file': None, 'database_url': 'postgresql://unused', 'azure_openai_endpoint': 'https://unit-test.openai.azure.com/',
    'azure_openai_api_key': 'dummy-key', 'azure_openai_deployment_name': 'my-deployment',
    'azure_openai_api_version': '2025-01-01-preview',
}


def make_row(folder, dataset='demo', language='en', id=1, common=7, url='', district='', name='Scheme', details='Text'):
    path = folder / f'{dataset}_schemes_{"eng" if language == "en" else "mar"}.csv'
    path.write_text(
        'id,common_scheme_id,scheme_name,scheme_url,district,details,sources,url_validation_failed\n'
        f'{id},{common},{name},{url},{district},{details},"Guide | https://a.gov.in/g.pdf\nForm | https://a.gov.in/f",'
        'Form | https://a.gov.in/f [Timeout]\n',
        encoding='utf-8',
    )
    return next(read_rows(path))


def make_scheme(row, **changes) -> Scheme:
    values = dict(
        row_key=row.key,
        language_code=row.language,
        government_level='state',
        categories=['award', 'awards'],
        beneficiary_types=['student', 'women', 'students'],
        tags=[],
        geographical_coverage=dict(
            coverage_type='unknown', states=[], districts=[], implementation_locations=[], district_specific=False
        ),
        scheme_status='active',
        application_status='unknown',
        translation=dict(scheme_name=row.scheme_name, search_text='loan for women'),
        warnings=[],
    )
    return Scheme.model_validate({**values, **changes})


def rules(*groups, logic='all', unresolved=()) -> dict:
    """Stored rules. Each group is (logic, [(field, operator, value), ...])."""
    return {
        'logic': logic,
        'groups': [
            {'logic': group_logic, 'conditions': [
                {'field': name, 'operator': operator, 'value': value, 'unit': None, 'evidence': {}}
                for name, operator, value in conditions
            ]}
            for group_logic, conditions in groups
        ],
        'unresolved_conditions': [{'category': category, 'summary': summary} for category, summary in unresolved],
    }


class ScriptedModel:
    """Stands in for the LLM: returns the given replies in order and records every request."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.tool_choices = []

    def bind_tools(self, tools, tool_choice=None):
        parent = self

        class Bound:
            async def ainvoke(self, messages):
                parent.requests.append(messages)
                parent.tool_choices.append(tool_choice)
                reply = parent.replies.pop(0)
                if isinstance(reply, Exception):
                    raise reply
                return reply

        return Bound()
