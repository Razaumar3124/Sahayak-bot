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
# In the order of DISTRICTS.
_MARATHI_NAMES = (
    'अहिल्यानगर', 'अकोला', 'अमरावती', 'बीड', 'भंडारा', 'बुलढाणा', 'चंद्रपूर', 'छत्रपती संभाजीनगर', 'धाराशिव', 'धुळे', 'गडचिरोली',
    'गोंदिया', 'हिंगोली', 'जळगाव', 'जालना', 'कोल्हापूर', 'लातूर', 'मुंबई शहर', 'मुंबई उपनगर', 'नागपूर', 'नांदेड', 'नंदुरबार', 'नाशिक',
    'पालघर', 'परभणी', 'पुणे', 'रायगड', 'रत्नागिरी', 'सांगली', 'सातारा', 'सिंधुदुर्ग', 'सोलापूर', 'ठाणे', 'वर्धा', 'वाशिम', 'यवतमाळ',
)
_OTHER_NAMES |= dict(zip((re.sub(r'\s', '', name) for name in _MARATHI_NAMES), DISTRICTS, strict=True))
_OTHER_NAMES |= {'अहमदनगर': 'Ahilyanagar', 'औरंगाबाद': 'Chhatrapati Sambhaji Nagar', 'उस्मानाबाद': 'Dharashiv', 'मुंबई': 'Mumbai City'}
_LOOKUP = {re.sub(r'\W', '', name).lower(): name for name in DISTRICTS} | _OTHER_NAMES


def find_district(name: str) -> str | None:
    """The standard name for a district, accepting old and Marathi names and forms such as `Osmanabad (Dharashiv)`."""
    text = re.sub(r'\(.*?\)|\bdistrict\b|जिल्हा', '', name.lower())
    # Python counts Marathi vowel signs as non-word characters, so that script is kept as it is.
    return _LOOKUP.get(re.sub(r'[^\w\u0900-\u097F]', '', text))
