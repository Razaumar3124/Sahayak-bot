"""Compares stored eligibility rules with the user's facts.

Every condition is true, false or unknown. Only facts with clear, comparable values can fail a condition;
free text such as occupation can confirm one but never reject the user.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from app.schemas.profile import FACT_FOR_FIELD, rule_values
from app.utils.districts import find_district

MAX_REASONS = 6
_WORDS = {
    'eq': 'is', 'neq': 'is not', 'gt': 'above', 'gte': 'at least', 'lt': 'below', 'lte': 'at most', 'in': 'is one of',
    'not_in': 'is none of', 'between': 'between', 'exists': 'is known',
}
# A mismatch in any other field is reported as unknown, because its stored values are not standardized.
_CAN_FAIL = {
    'applicant.age', 'applicant.gender', 'applicant.category', 'applicant.marital_status', 'applicant.is_widow',
    'applicant.is_orphan', 'applicant.disability_percent', 'applicant.residence_state', 'applicant.residence_district',
    'applicant.residence_type', 'applicant.annual_income_inr', 'applicant.bpl_status', 'household.annual_income_inr',
    'household.bpl_status', 'household.landholding_hectares', 'agriculture.land_area_hectares',
    'housing.owns_pucca_house', 'organization.is_registered', 'organization.member_count',
    'organization.women_member_percent', 'business.registration.udyam', 'project.investment_inr',
}
_CATEGORIES = {
    'sc': 'sc', 'scheduledcaste': 'sc', 'scheduledcastes': 'sc', 'st': 'st', 'scheduledtribe': 'st',
    'scheduledtribes': 'st', 'obc': 'obc', 'otherbackwardclass': 'obc', 'otherbackwardclasses': 'obc', 'vjnt': 'vjnt',
    'vj': 'vjnt', 'nt': 'vjnt', 'sbc': 'sbc', 'specialbackwardclass': 'sbc', 'specialbackwardclasses': 'sbc',
    'ews': 'ews', 'general': 'general', 'open': 'general',
}
# People in these groups may also count as the other one, so a mismatch proves nothing.
_OVERLAPPING = {frozenset(('vjnt', 'obc')), frozenset(('sbc', 'obc')), frozenset(('ews', 'general'))}
_RELIGIONS = {'muslim', 'christian', 'sikh', 'buddhist', 'parsi', 'jain'}


@dataclass
class Check:
    """`value` is None when unknown. `ask` holds facts the user could give; `verify` needs a person to check."""

    value: bool | None
    ask: list[str] = field(default_factory=list)
    verify: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def _plain(value: Any) -> str:
    return re.sub(r'\W|_', '', str(value)).lower()


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else [value]


def describe(condition: dict[str, Any]) -> str:
    operator, value = condition['operator'], condition['value']
    if operator == 'manual_review' or condition['field'] == 'manual_review':
        return str(value).replace('_', ' ')
    name = condition['field'].split('.')[-1].replace('_inr', '').replace('_', ' ')
    if isinstance(value, bool):
        value = 'yes' if value else 'no'
    elif isinstance(value, list):
        value = (' and ' if operator == 'between' else ', ').join(map(str, value))
    unit = '' if condition['unit'] in (None, 'years') else f' {condition["unit"]}'
    text = f'{name} {_WORDS[operator]} {value if value is not None else ""}{unit}'
    return text.replace('_', ' ').strip()


def _category_matches(allowed: list, values: dict[str, Any]) -> tuple[bool | None, str | None]:
    """(match, fact to ask for). Rules mix caste categories and minority religions in one list."""
    names = [_plain(item) for item in allowed]
    categories = {_CATEGORIES[name] for name in names if name in _CATEGORIES}
    religions = _RELIGIONS if {'minority', 'minorities'} & set(names) else {name for name in names if name in _RELIGIONS}
    category, religion = values.get('applicant.category'), _plain(values.get('religion', ''))
    if category in categories or (religion and religion in religions):
        return True, None
    if categories and category is None:
        return None, 'category'
    if religions and not religion:
        return None, 'religion'
    unclear = any(name not in _CATEGORIES and name not in _RELIGIONS and name not in ('minority', 'minorities') for name in names)
    overlapping = any(frozenset((category, other)) in _OVERLAPPING for other in categories)
    return (None if unclear or overlapping else False), None


def _compare(operator: str, actual: Any, expected: Any, name: str) -> bool:
    if operator in ('in', 'not_in', 'eq', 'neq'):
        if name == 'applicant.residence_district':
            expected = [find_district(str(item)) or item for item in _as_list(expected)]
        found = _plain(actual) in {_plain(item) for item in _as_list(expected)}
        return found if operator in ('in', 'eq') else not found
    if operator == 'between':
        return expected[0] <= actual <= expected[1]
    return {'gt': actual > expected, 'gte': actual >= expected, 'lt': actual < expected, 'lte': actual <= expected}[operator]


def _check_condition(condition: dict[str, Any], values: dict[str, Any]) -> Check:
    name, operator, expected = condition['field'], condition['operator'], condition['value']
    text = describe(condition)
    unknown = Check(None, verify=[text])
    if name == 'manual_review' or operator == 'manual_review':
        return unknown
    if name == 'applicant.category' and operator in ('in', 'eq', 'not_in', 'neq'):
        result, ask = _category_matches(_as_list(expected), values)
        if ask:
            return Check(None, ask=[ask])
        if result is not None and operator in ('not_in', 'neq'):
            result = not result
    elif name not in values:
        return Check(None, ask=[FACT_FOR_FIELD[name]]) if name in FACT_FOR_FIELD else unknown
    elif operator == 'exists':
        result = True
    else:
        try:
            result = _compare(operator, values[name], expected, name)
        except (TypeError, ValueError, IndexError, KeyError):
            return unknown  # The stored value has an unusable shape.
        if not result and name not in _CAN_FAIL:
            return unknown
    if result is None:
        return unknown
    return Check(result, failed=[] if result else [text])


def _combine(logic: str, checks: list[Check]) -> Check:
    """Three-valued `all`/`any`. Only the parts that can still change the result are reported."""
    decisive = logic == 'any'  # One true decides `any`; one false decides `all`.
    if any(check.value is decisive for check in checks):
        failed = [reason for check in checks for reason in check.failed if check.value is False]
        return Check(decisive, failed=[] if decisive else failed)
    open_checks = [check for check in checks if check.value is None]
    if not open_checks:
        return Check(not decisive, failed=[reason for check in checks for reason in check.failed])
    return Check(
        None,
        ask=[item for check in open_checks for item in check.ask],
        verify=[item for check in open_checks for item in check.verify],
    )


def _check_rules(rules: dict[str, Any], values: dict[str, Any]) -> Check:
    return _combine(rules['logic'], [
        _combine(group['logic'], [_check_condition(condition, values) for condition in group['conditions']])
        for group in rules['groups']
    ])


def _matching(rules: dict[str, Any], values: dict[str, Any]) -> list[str]:
    """The conditions of a rule set that hold for the user."""
    return [
        describe(condition) for group in rules['groups'] for condition in group['conditions']
        if _check_condition(condition, values).value
    ]


def _outside_area(scheme: dict[str, Any], values: dict[str, Any]) -> str | None:
    coverage = scheme.get('geographical_coverage') or {}
    district, state = values.get('applicant.residence_district'), values.get('applicant.residence_state')
    allowed = [scheme['implementing_district']] if scheme.get('implementing_district') else []
    if not allowed and coverage.get('coverage_type') == 'district':
        allowed = [found for name in coverage.get('districts') or [] if (found := find_district(name))]
    if district and allowed and district not in allowed:
        return f'only for {", ".join(allowed)} district'
    states = coverage.get('states') or []
    if state and coverage.get('coverage_type') == 'state' and states and _plain(state) not in map(_plain, states):
        return f'only for {", ".join(states)}'
    return None


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))[:MAX_REASONS]


def check_eligibility(scheme: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    """A preliminary result: not_eligible, conditions_met, incomplete or verify_manually. Never an approval."""
    values = rule_values(profile)
    if reason := _outside_area(scheme, values):
        return {'status': 'not_eligible', 'reasons': [reason]}
    rules, exclusions = scheme.get('eligibility_rules'), scheme.get('exclusion_rules')
    excluded = _check_rules(exclusions, values) if exclusions and exclusions['groups'] else Check(False)
    if excluded.value:
        return {'status': 'not_eligible', 'reasons': _unique(['excluded: ' + text for text in _matching(exclusions, values)])}
    if not rules:
        return {'status': 'verify_manually', 'note': 'no eligibility rules recorded'}
    result = _check_rules(rules, values) if rules['groups'] else Check(None)
    if result.value is False:
        return {'status': 'not_eligible', 'reasons': _unique(result.failed)}
    # Conditions about taking part in or completing a scheme apply later, so they do not affect eligibility.
    unresolved = [
        item['summary'] for part in (rules, exclusions) if part for item in part['unresolved_conditions']
        if item['category'] in ('eligibility', 'exclusion', 'other')
    ]
    ask = _unique(result.ask + excluded.ask)
    verify = _unique(result.verify + unresolved)
    must_not = _unique(excluded.verify)
    status = 'incomplete' if ask or verify or must_not or result.value is None else 'conditions_met'
    found = {'status': status, 'ask_user': ask, 'also_required': verify, 'must_not_apply': must_not}
    return {name: value for name, value in found.items() if value}
