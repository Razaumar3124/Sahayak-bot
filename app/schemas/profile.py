"""Facts a user can share, under short names for the model, and how they map to the fields used in rules."""

import re
from typing import Any, Literal, get_args

from app.utils.districts import find_district

FactName = Literal[
    'age', 'gender', 'category', 'religion', 'marital_status', 'is_orphan', 'disability_percent', 'state', 'district',
    'residence_type', 'annual_income', 'household_income', 'is_bpl', 'occupation', 'employment_status',
    'education_level', 'education_course', 'marks_percent', 'land_hectares', 'owns_pucca_house', 'organization_type',
    'organization_registered', 'member_count', 'women_member_percent', 'business_type', 'business_sector',
    'has_udyam_registration', 'project_investment',
]

_CHOICES = {
    'gender': ('female', 'male', 'transgender'),
    'category': ('sc', 'st', 'obc', 'vjnt', 'sbc', 'ews', 'general'),
    'marital_status': ('married', 'unmarried', 'widowed', 'divorced'),
    'residence_type': ('rural', 'urban'),
}
# The model sometimes passes on the user's own word instead of the standard one.
_OTHER_WORDS = {
    'gender': {
        'woman': 'female', 'women': 'female', 'girl': 'female', 'mahila': 'female', 'महिला': 'female', 'स्त्री': 'female',
        'man': 'male', 'men': 'male', 'boy': 'male', 'purush': 'male', 'पुरुष': 'male',
    },
    'marital_status': {'widow': 'widowed', 'widower': 'widowed', 'vidhwa': 'widowed', 'विधवा': 'widowed', 'single': 'unmarried'},
}
_YES_NO = {'is_orphan', 'is_bpl', 'owns_pucca_house', 'organization_registered', 'has_udyam_registration'}
_NUMBERS = {
    'age': 120, 'disability_percent': 100, 'marks_percent': 100, 'women_member_percent': 100, 'annual_income': None,
    'household_income': None, 'land_hectares': None, 'member_count': None, 'project_investment': None,
}
_UNITS = {'lakh': 1e5, 'lac': 1e5, 'crore': 1e7}

_RULE_FIELDS = {
    'age': ('applicant.age',), 'gender': ('applicant.gender',), 'category': ('applicant.category',),
    'marital_status': ('applicant.marital_status',), 'is_orphan': ('applicant.is_orphan',),
    'disability_percent': ('applicant.disability_percent',), 'state': ('applicant.residence_state',),
    'district': ('applicant.residence_district',), 'residence_type': ('applicant.residence_type',),
    'annual_income': ('applicant.annual_income_inr',), 'household_income': ('household.annual_income_inr',),
    'is_bpl': ('applicant.bpl_status', 'household.bpl_status'), 'occupation': ('applicant.occupation',),
    'employment_status': ('applicant.employment_status',), 'education_level': ('education.level',),
    'education_course': ('education.course',), 'marks_percent': ('education.marks_percent',),
    'land_hectares': ('agriculture.land_area_hectares', 'household.landholding_hectares'),
    'owns_pucca_house': ('housing.owns_pucca_house',), 'organization_type': ('organization.type',),
    'organization_registered': ('organization.is_registered',), 'member_count': ('organization.member_count',),
    'women_member_percent': ('organization.women_member_percent',), 'business_type': ('business.legal_type',),
    'business_sector': ('business.sector',), 'has_udyam_registration': ('business.registration.udyam',),
    'project_investment': ('project.investment_inr',),
}
FACT_FOR_FIELD = {field: fact for fact, fields in _RULE_FIELDS.items() for field in fields} | {
    'applicant.is_widow': 'marital_status',
    'applicant.residence_state': 'district',  # The district also gives the state.
}


def parse_fact(name: str, value: str) -> Any:
    """Check and convert one fact. Raises ValueError with a message the model can act on."""
    if name not in get_args(FactName):
        raise ValueError('unknown fact')
    value = ' '.join(value.split())
    lowered = value.lower()
    if not value or len(value) > 100:
        raise ValueError('must be 1 to 100 characters')
    if name in _YES_NO:
        if lowered not in ('yes', 'no', 'true', 'false'):
            raise ValueError('must be yes or no')
        return lowered in ('yes', 'true')
    if name in _NUMBERS:
        match = re.fullmatch(r'(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(lakhs?|lacs?|crores?)?\s*%?', lowered.replace(',', ''))
        if not match:
            raise ValueError('must be a number')
        number = float(match[1]) * _UNITS.get((match[2] or '').rstrip('s'), 1)
        if _NUMBERS[name] is not None and number > _NUMBERS[name]:
            raise ValueError(f'must be at most {_NUMBERS[name]}')
        return int(number) if number.is_integer() else number
    if name == 'district':
        if not (district := find_district(value)):
            raise ValueError('not a district of Maharashtra; use its English name')
        return district
    if name in _CHOICES:
        choice = _OTHER_WORDS.get(name, {}).get(lowered, lowered)
        if choice not in _CHOICES[name]:
            raise ValueError(f'must be one of {", ".join(_CHOICES[name])}')
        return choice
    return lowered if name != 'state' else value.title()


def rule_values(profile: dict[str, Any]) -> dict[str, Any]:
    """The profile under the field names used in rules, plus facts that follow from others."""
    values = {field: value for fact, value in profile.items() for field in _RULE_FIELDS.get(fact, ())}
    if 'district' in profile:
        values.setdefault('applicant.residence_state', 'Maharashtra')
    if marital := profile.get('marital_status'):
        values['applicant.is_widow'] = marital == 'widowed' and profile.get('gender') != 'male'
    if 'religion' in profile:
        values['religion'] = profile['religion']
    return values
