"""Maharashtra district names. The spelling matches `schemes.implementing_district`."""

import re

DISTRICTS = (
    'Ahilyanagar', 'Akola', 'Amravati', 'Beed', 'Bhandara', 'Buldhana', 'Chandrapur', 'Chhatrapati Sambhaji Nagar',
    'Dharashiv', 'Dhule', 'Gadchiroli', 'Gondia', 'Hingoli', 'Jalgaon', 'Jalna', 'Kolhapur', 'Latur', 'Mumbai City',
    'Mumbai Suburban', 'Nagpur', 'Nanded', 'Nandurbar', 'Nashik', 'Palghar', 'Parbhani', 'Pune', 'Raigad', 'Ratnagiri',
    'Sangli', 'Satara', 'Sindhudurg', 'Solapur', 'Thane', 'Wardha', 'Washim', 'Yavatmal',
)
_OTHER_NAMES = {
    'ahmednagar': 'Ahilyanagar', 'ahmadnagar': 'Ahilyanagar', 'aurangabad': 'Chhatrapati Sambhaji Nagar',
    'sambhajinagar': 'Chhatrapati Sambhaji Nagar', 'chhatrapatisambhajinagar': 'Chhatrapati Sambhaji Nagar',
    'osmanabad': 'Dharashiv', 'mumbai': 'Mumbai City', 'bombay': 'Mumbai City', 'bid': 'Beed', 'buldana': 'Buldhana',
    'gondiya': 'Gondia', 'nasik': 'Nashik', 'poona': 'Pune', 'raigarh': 'Raigad', 'amaravati': 'Amravati',
}
_LOOKUP = {re.sub(r'\W', '', name).lower(): name for name in DISTRICTS} | _OTHER_NAMES


def find_district(name: str) -> str | None:
    """The standard name for a district, accepting old names and forms such as `Osmanabad (Dharashiv)`."""
    text = re.sub(r'\(.*?\)|\bdistrict\b', '', name.lower())
    return _LOOKUP.get(re.sub(r'\W', '', text))
