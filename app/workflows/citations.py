"""Finds and checks the scheme IDs and links in a reply."""

import re

_ID_RE = re.compile(r'\[#(\d+)\]')
_ID_LIST_RE = re.compile(r'\[#\d+(?:\s*,\s*#?\d+)+\]')
_URL_RE = re.compile(r'https?://[^\s<>"\'\\\])]+')


def normalize_ids(text: str) -> str:
    """Rewrite `[#1, #2]` as `[#1][#2]`."""
    return _ID_LIST_RE.sub(lambda match: ''.join(f'[#{number}]' for number in re.findall(r'\d+', match[0])), text)


def cited_ids(text: str) -> list[str]:
    return list(dict.fromkeys(_ID_RE.findall(text)))


def find_urls(text: str) -> list[str]:
    return list(dict.fromkeys(url.rstrip('.,;:*_') for url in _URL_RE.findall(text)))


def remove_urls(text: str, urls: list[str]) -> str:
    for url in sorted(urls, key=len, reverse=True):
        text = re.sub(re.escape(url) + r'(?=$|[\s<>"\'\\\]).,;:*_])', '', text)
    return re.sub(r'\[([^\]]*)\]\(\s*\)', r'\1', text).strip()
