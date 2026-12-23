"""Extract labelled links from source fields, marking the ones already known to be broken."""

import json
import re

_URL_RE = re.compile(r'(?:blob:|chrome-extension://|file://|https?://)[^\s"<>]+')
_REASON_RE = re.compile(r'\[([^\[\]]*)\]\s*$')
FAILED_FIELD = 'url_validation_failed'
_LINK_FIELDS = (
    'apply_url', 'application_url', 'sources_url', 'sources',
    'application_process', FAILED_FIELD, 'scheme_url', 'source_site',
)


def _trim(url: str) -> str:
    """Drop trailing punctuation and unmatched brackets, keeping balanced ones such as `(FAQ)`."""
    while url:
        last = url[-1]
        if last in ".,;:'" or (last == ')' and url.count(')') > url.count('(')) or (
            last == ']' and url.count(']') > url.count('[')
        ):
            url = url[:-1]
        else:
            break
    return url


def find_urls(text: str | None) -> list[str]:
    return [url for match in _URL_RE.findall(text or '') if (url := _trim(match))]


def _labelled(line: str):
    """Yield (label, url) pairs from `Label | URL`, `Label: URL`, a bare URL or a JSON object."""
    if line.startswith('{'):
        try:
            data = json.loads(line)
        except ValueError:
            data = None
        if isinstance(data, dict):
            for key, value in data.items():
                for url in find_urls(json.dumps(value, ensure_ascii=False)):
                    yield key, url
            return
    start = 0
    for url in find_urls(line):
        at = line.index(url, start)
        label = line[start:at].strip().rstrip('|:').strip(' ,;')
        start = at + len(url)
        yield (label if re.search(r'\w', label) else None), url


def parse_links(text: str | None, with_reason: bool = False) -> list[dict]:
    found: dict[str, dict] = {}
    for line in (text or '').splitlines():
        line = line.strip()
        reason = None
        if with_reason and (match := _REASON_RE.search(line)):
            reason, line = match.group(1), line[: match.start()].strip()
        for label, url in _labelled(line):
            entry = {'label': label, 'url': url}
            if with_reason:
                entry['reason'] = reason
            found.setdefault(url, entry)
    return list(found.values())


def build_links(source_content: dict, scheme_url: str | None) -> list[dict]:
    """All web links of a source row as {label, url, status[, reason]}.

    `failed` means the scraper could not open the link. `unchecked` means no failure was recorded,
    not that the link was tested. `file:` and `blob:` links are left out because nobody can open them.
    """
    fields = {**source_content, 'scheme_url': scheme_url}
    failed = {link['url']: link['reason'] for link in parse_links(fields.get(FAILED_FIELD), with_reason=True)}
    # Free text gives sentence fragments, not labels, so only these two fields supply labels.
    labels = {link['url']: link['label'] for key in (FAILED_FIELD, 'sources') for link in parse_links(fields.get(key))}
    links: dict[str, dict] = {}
    for key in _LINK_FIELDS:
        for url in find_urls(fields.get(key)):
            if url in links or not url.startswith(('http://', 'https://')):
                continue
            links[url] = {'label': labels.get(url), 'url': url, 'status': 'failed' if url in failed else 'unchecked'}
            if failed.get(url):
                links[url]['reason'] = failed[url]
    return list(links.values())
