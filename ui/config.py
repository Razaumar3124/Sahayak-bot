"""Settings of the test UI. It does not read .env, so it never handles the backend's secrets."""

import os

API_URL = os.environ.get('SAHAYAK_API_URL', 'http://127.0.0.1:8000').rstrip('/')
CONNECT_TIMEOUT = 5
# Longer than the backend's own limit (REQUEST_TIMEOUT_SECONDS, 90 by default), so its error message arrives first.
CHAT_TIMEOUT = 120
QUICK_TIMEOUT = 15
MAX_MESSAGE_LENGTH = 2000  # The backend refuses longer messages.

SAMPLE_QUESTIONS = {
    'Find schemes': [
        'I am a 30 year old woman in Pune and want to start a small business. Which schemes can help me?',
        'मी साताऱ्यातील शेतकरी आहे. ठिबक सिंचनासाठी कोणती योजना आहे?',
        'Mazya mulila college sathi scholarship pahije, kontya yojana aahet?',
    ],
    'Eligibility': [
        'Who is eligible for the PMEGP scheme?',
        'विधवा पेन्शन योजनेसाठी पात्रता काय आहे?',
    ],
    'Benefits': [
        'What are the benefits of the Startup India Seed Fund Scheme?',
        'PMEGP madhe kiti subsidy milte?',
    ],
    'How to apply': [
        'How do I apply for PMEGP and which documents are needed?',
        'आंतरजातीय विवाह योजनेसाठी अर्ज कसा करायचा?',
    ],
    'Memory (ask after another question)': [
        'What documents do I need for the first one?',
        'माझ्याबद्दल तुम्हाला काय माहिती आहे?',
        'Mi tyasathi patra aahe ka?',
    ],
}
