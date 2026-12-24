import pytest

from app.schemas.profile import parse_fact
from app.tools.eligibility import check_eligibility
from app.utils.districts import find_district
from tests.helpers import rules


@pytest.mark.parametrize('name,value,expected', [
    ('age', '30', 30), ('annual_income', '₹2.5 lakh', 250000), ('household_income', '1,20,000', 120000),
    ('district', 'Osmanabad', 'Dharashiv'), ('district', 'aurangabad district', 'Chhatrapati Sambhaji Nagar'),
    ('is_bpl', 'Yes', True), ('category', 'SC', 'sc'), ('occupation', ' Farmer ', 'farmer'),
    ('gender', 'Mahila', 'female'), ('gender', 'महिला', 'female'), ('gender', 'man', 'male'), ('marital_status', 'widow', 'widowed'),
])
def test_facts_are_standardized(name, value, expected):
    assert parse_fact(name, value) == expected


@pytest.mark.parametrize('name,value', [
    ('age', 'thirty'), ('age', '500'), ('district', 'Belagavi'), ('is_bpl', 'maybe'), ('category', 'rich'),
    ('occupation', 'x' * 101), ('aadhaar', '123412341234'),
])
def test_bad_facts_are_refused(name, value):
    with pytest.raises(ValueError):
        parse_fact(name, value)


def status(conditions, profile, **scheme):
    return check_eligibility({'eligibility_rules': rules(('all', conditions)), 'exclusion_rules': None, **scheme}, profile)


AGE = ('applicant.age', 'between', [18, 50])


def test_met_failed_and_missing():
    assert status([AGE], {'age': 18}) == {'status': 'conditions_met'}
    assert status([AGE], {'age': 51}) == {'status': 'not_eligible', 'reasons': ['age between 18 and 50']}
    assert status([AGE], {'gender': 'male'}) == {'status': 'incomplete', 'ask_user': ['age']}


def test_missing_rules_are_never_a_pass():
    result = check_eligibility({'eligibility_rules': None, 'exclusion_rules': None}, {'age': 30})
    assert result['status'] == 'verify_manually'


def test_manual_and_unresolved_conditions_are_kept():
    stored = rules(('all', [AGE, ('manual_review', 'manual_review', 'first_time_buyer')]),
                   unresolved=[('eligibility', 'Income limit unclear'), ('participation', 'Attend training')])
    result = check_eligibility({'eligibility_rules': stored, 'exclusion_rules': None}, {'age': 30})
    assert result == {'status': 'incomplete', 'also_required': ['first time buyer', 'Income limit unclear']}


def test_free_text_facts_never_reject():
    condition = [('applicant.occupation', 'eq', 'street_vendor')]
    assert status(condition, {'occupation': 'street vendor'})['status'] == 'conditions_met'
    assert status(condition, {'occupation': 'hawker'})['status'] == 'incomplete'


@pytest.mark.parametrize('allowed,profile,expected', [
    (['Scheduled Caste', 'ST'], {'category': 'sc'}, 'conditions_met'),
    (['scheduled_tribe'], {'category': 'sc'}, 'not_eligible'),
    (['OBC'], {'category': 'vjnt'}, 'incomplete'),  # VJNT may count as OBC in central schemes.
    (['sc', 'neo_buddhist'], {'category': 'obc'}, 'incomplete'),
    (['muslim', 'jain'], {'category': 'obc'}, 'incomplete'),
    (['muslim', 'jain'], {'religion': 'jain'}, 'conditions_met'),
])
def test_categories(allowed, profile, expected):
    assert status([('applicant.category', 'in', allowed)], profile)['status'] == expected


def test_any_group_needs_one_match():
    stored = rules(('all', [('applicant.category', 'eq', 'sc'), ('applicant.age', 'lte', 37)]),
                   ('all', [('applicant.category', 'eq', 'general'), ('applicant.age', 'lte', 32)]), logic='any')
    scheme = {'eligibility_rules': stored, 'exclusion_rules': None}
    assert check_eligibility(scheme, {'category': 'sc', 'age': 35})['status'] == 'conditions_met'
    assert check_eligibility(scheme, {'category': 'general', 'age': 35})['status'] == 'not_eligible'
    assert check_eligibility(scheme, {'category': 'sc'})['ask_user'] == ['age']


def test_exclusions():
    excluded = rules(('any', [('applicant.employment_status', 'eq', 'government_employee'), ('applicant.age', 'gt', 60)]), logic='any')
    result = status([AGE], {'age': 30, 'employment_status': 'government employee'}, exclusion_rules=excluded)
    assert result == {'status': 'not_eligible', 'reasons': ['excluded: employment status is government employee']}
    assert status([AGE], {'age': 30, 'employment_status': 'unemployed'}, exclusion_rules=excluded)['must_not_apply']


def test_area():
    assert status([AGE], {'age': 30, 'district': 'Pune'}, implementing_district='Latur')['reasons'] == ['only for Latur district']
    coverage = {'coverage_type': 'state', 'states': ['Kerala'], 'districts': []}
    assert status([AGE], {'age': 30, 'district': 'Pune'}, geographical_coverage=coverage)['status'] == 'not_eligible'
    assert status([AGE], {'age': 30, 'district': 'Pune'}, geographical_coverage={'coverage_type': 'unknown'})['status'] == 'conditions_met'


def test_widow_follows_from_marital_status():
    condition = [('applicant.is_widow', 'eq', True)]
    assert status(condition, {'marital_status': 'widowed'})['status'] == 'conditions_met'
    assert status(condition, {'marital_status': 'widowed', 'gender': 'male'})['status'] == 'not_eligible'


def test_marathi_district_names():
    names = {'सातारा': 'Satara', 'नागपूर': 'Nagpur', 'पुणे जिल्हा': 'Pune', 'उस्मानाबाद': 'Dharashiv', 'मुंबई उपनगर': 'Mumbai Suburban'}
    assert {name: find_district(name) for name in names} == names
    assert find_district('गोवा') is None
