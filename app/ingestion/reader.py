import csv
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from app.utils.links import build_links

# Part of every stored `input_hash`. Changing it marks all loaded rows as changed.
EXTRACTION_VERSION = 2

NULLS = {'', 'null', 'none', 'nan', 'n/a', '\\n', '[]', '{}'}

SOURCE_CONTENT_ALLOWLIST = (
    'department',
    'department_name',
    'publication_date',
    'tags',
    'details',
    'benefits',
    'eligibility',
    'exclusions',
    'application_process',
    'documents_required',
    'faq',
    'sources',
    'sources_url',
    'scheme_category',
    'source_category',
    'status',
    'district',
    'target_area',
    'beneficiary',
    'beneficiaries',
    'source_site',
    'start_date',
    'end_date',
    'publish_date',
    'apply_url',
    'application_url',
    'url_validation_failed',
    'state',
    'location',
    'implementation_location',
    'contact_email',
    'contact_info',
)

_EMAIL_RE = re.compile(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}')


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if stripped.lower() in NULLS:
        return None
    return stripped


def dataset_of(filename: str) -> str:
    """`zilla_parishad_schemes_mar.csv` -> `zilla_parishad`. The same for both languages."""
    return re.sub(r'_schemes_(eng|en|mar|mr)$', '', Path(filename).stem.lower())


def extract_emails(fields: dict[str, str]) -> list[str]:
    """Extract deduplicated email addresses from application/contact fields."""
    seen: set[str] = set()
    emails: list[str] = []
    for key in ('contact_email', 'application_process', 'details', 'faq', 'sources'):
        text = fields.get(key)
        if not text:
            continue
        for email in _EMAIL_RE.findall(text):
            lower = email.lower()
            if lower not in seen:
                seen.add(lower)
                emails.append(lower)
    return emails


@dataclass(frozen=True)
class Row:
    key: str
    identity: str
    language: str
    scheme_name: str
    scheme_url: str | None
    gr_number: str | None
    source_content: dict[str, str]
    links: list[dict]
    extracted_emails: list[str]
    fingerprint: str
    dataset: str
    # `<dataset>:<id>`, shared by the English and Marathi versions of a scheme. The bare number
    # is not enough because different datasets reuse it.
    common_scheme_id: str | None


def read_rows(path: Path, language: str | None = None, mapping: dict[str, str] | None = None):
    csv.field_size_limit(20_000_000)
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or 'scheme_name' not in reader.fieldnames:
            raise ValueError(f'{path.name}: expected scheme_name header')
        occurrences: dict[str, int] = {}
        for number, raw in enumerate(reader, start=2):
            if None in raw:
                raise ValueError(f'{path.name} record {number}: extra CSV columns')
            cleaned = {k: v for k, x in raw.items() if (v := clean(x)) is not None}
            lang = language or cleaned.get('language_code') or cleaned.get('source_language')
            lang = {'eng': 'en', 'mar': 'mr', 'english': 'en', 'marathi': 'mr'}.get((lang or '').lower(), lang)
            if not lang:
                stem = path.stem.lower()
                lang = 'mr' if stem.endswith(('_mar', '_mr')) else 'en' if stem.endswith(('_eng', '_en')) else None
            if lang not in {'en', 'mr'}:
                raise ValueError(f'{path.name}: specify --language en or mr')
            key = f'{path.name}:{cleaned.get("id", number)}'
            occurrences[key] = occurrences.get(key, 0) + 1
            if occurrences[key] > 1:
                key = f'{key}#dup{occurrences[key]}'

            scheme_name = cleaned.get('scheme_name') or ''
            scheme_url = cleaned.get('scheme_url')
            gr_number = cleaned.get('gr_number') or cleaned.get('government_resolution_number')

            # Reviewed mappings override automatic identity. Only explicit myScheme slug is auto-linked.
            url = urlsplit(scheme_url or '')
            match = re.fullmatch(r'/(?:mr/|en/)?schemes/([a-zA-Z0-9_-]+)/?', url.path)
            if mapping and key in mapping:
                identity = 'reviewed:' + mapping[key]
            elif url.hostname in {'myscheme.gov.in', 'www.myscheme.gov.in'} and match:
                identity = 'myscheme:' + match.group(1).lower()
            else:
                identity = 'legacy:' + key

            source_content = {k: cleaned[k] for k in SOURCE_CONTENT_ALLOWLIST if k in cleaned}
            extracted_emails = extract_emails(source_content)

            fingerprint = digest({
                'schema_version': EXTRACTION_VERSION,
                'scheme_name': scheme_name,
                'scheme_url': scheme_url,
                'source_content': source_content,
                'language': lang,
                'identity': identity,
            })

            dataset = dataset_of(path.name)
            common_id = cleaned.get('common_scheme_id') or cleaned.get('common_id')

            yield Row(
                key=key,
                identity=identity,
                language=lang,
                scheme_name=scheme_name,
                scheme_url=scheme_url,
                gr_number=gr_number,
                source_content=source_content,
                links=build_links(source_content, scheme_url),
                extracted_emails=extracted_emails,
                fingerprint=fingerprint,
                dataset=dataset,
                common_scheme_id=f'{dataset}:{common_id}' if common_id else None,
            )
