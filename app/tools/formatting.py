"""Reduces database rows to the few fields the model needs."""

from typing import Any

from app.config import SEARCH_TEXT_LIMIT
from app.tools.eligibility import check_eligibility, describe

MAX_LINKS = 5
MAX_SIMILAR = 6
NOT_RECORDED = 'not recorded'


def compact(data: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in data.items() if value not in (None, '', [], {})}


def _status(row: dict[str, Any]) -> dict[str, Any]:
    """An unknown application status is stated, because the model otherwise assumes that applications are open."""
    return {
        'applications': NOT_RECORDED if row['application_status'] == 'unknown' else row['application_status'],
        'scheme_status': row.get('scheme_status') if row.get('scheme_status') in ('inactive', 'archived') else None,
    }


def _shorten(value: str | None) -> str | None:
    if not value or len(value) <= SEARCH_TEXT_LIMIT:
        return value
    return value[:SEARCH_TEXT_LIMIT].rsplit(' ', 1)[0] + ' …'


def format_match(row: dict[str, Any], eligibility: dict[str, Any] | None, similar: list[dict[str, Any]]) -> dict[str, Any]:
    criteria = _shorten(_criteria(row))
    return compact({
        'id': row['id'], 'name': row['name'], 'by': row['authority'], 'level': row['government_level'],
        'only_in_district': row['implementing_district'], **_status(row), 'summary': row['summary'],
        'benefits': _shorten(row['benefits_description'] or '; '.join(item['summary'] for item in row['benefit_details'] or [])),
        'criteria': criteria,
        'for': None if criteria else row['beneficiary_description'],  # Mostly repeats the criteria.
        'exclusions': _shorten(_exclusions(row)),
        'eligibility': eligibility,
        'same_scheme_by': [{'id': other['id'], 'by': other['implementing_district'] or other['authority']} for other in similar[:MAX_SIMILAR]],
    })


def _rule_text(rules: dict[str, Any] | None) -> str | None:
    if not rules or not rules['groups']:
        return None
    groups = [f' {_joiner(group["logic"])} '.join(map(describe, group['conditions'])) for group in rules['groups']]
    return groups[0] if len(groups) == 1 else f' {_joiner(rules["logic"]).upper()} '.join(f'({group})' for group in groups)


def _joiner(logic: str) -> str:
    return 'and' if logic == 'all' else 'or'


def _unresolved(rules: dict[str, Any] | None) -> list[str]:
    return [item['summary'] for item in (rules or {}).get('unresolved_conditions', [])]


def _criteria(row: dict[str, Any]) -> str | None:
    """The description is the readable form of the rules. The rules fill in when it is missing."""
    return row['eligibility_description'] or _rule_text(row['eligibility_rules'])


def _exclusions(row: dict[str, Any]) -> str | None:
    return row['exclusion_description'] or _rule_text(row['exclusion_rules'])


def _overview(row, _):
    return compact({'about': row['description'] or row['summary'], 'for': row['beneficiary_description']})


def _eligibility(row, profile):
    return compact({
        'criteria': _criteria(row) or NOT_RECORDED,
        'for': row['beneficiary_description'],
        'other_conditions': None if row['eligibility_description'] else _unresolved(row['eligibility_rules']),
        'exclusions': _exclusions(row),
        'priority_given_to': _rule_text(row['preference_rules']),
        'user_check': check_eligibility(row, profile) if profile else None,
    })


def _benefits(row, _):
    items = row['benefit_details'] or []
    if not row['benefits_description']:
        return [compact({'benefit': item['summary'], 'condition': item['conditions']}) for item in items] or NOT_RECORDED
    conditions = list(dict.fromkeys(item['conditions'] for item in items if item['conditions']))
    return compact({'benefits': row['benefits_description'], 'conditions': conditions})


def _documents(row, _):
    documents = []
    for item in row['required_documents'] or []:
        note = item['condition'] or ('optional' if item['required'] is False else None)
        documents.append(f'{item["name"]} ({note})' if note else item['name'])
    return documents or row['documents_description'] or NOT_RECORDED


def _application(row, _):
    details = row['application_details'] or {}
    steps = [
        step['instruction'] + (f' (if: {step["condition"]})' if step['condition'] else '')
        for step in sorted(details.get('steps') or [], key=lambda step: step['step_order'] or 0)
    ]
    links = [compact({'label': link['label'], 'url': link['url']}) for link in details.get('links') or [] if link['status'] != 'failed']
    contact = ', '.join(filter(None, (details.get('contact_email'), details.get('contact_info'))))
    return compact({
        'mode': details.get('application_mode'),
        'steps': steps or row['application_instructions'] or NOT_RECORDED,
        'contact': contact,
        'official_links': links[:MAX_LINKS],
    })


_SECTIONS = {
    'overview': _overview, 'eligibility': _eligibility, 'benefits': _benefits, 'documents': _documents,
    'application': _application,
}


def format_details(row: dict[str, Any], sections: list[str], profile: dict[str, Any]) -> dict[str, Any]:
    return compact({
        'id': row['id'], 'name': row['name'], 'by': row['authority'], **_status(row),
        **{section: _SECTIONS[section](row, profile) for section in dict.fromkeys(sections)},
    })
