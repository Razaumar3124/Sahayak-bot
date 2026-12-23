"""Runs the tool calls of one model reply."""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import ToolCall, ToolMessage
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import SEARCH_RESULTS
from app.embeddings.model import Embedder
from app.retrieval.details import fetch_details
from app.retrieval.search import SearchFilters, search
from app.schemas.profile import parse_fact
from app.tools.definitions import TOOLS, GetSchemeDetails, SearchSchemes, UpdateUserProfile
from app.tools.eligibility import check_eligibility
from app.tools.formatting import format_details, format_match
from app.utils.districts import find_district

_PRIORITY = {'zilla_parishad': 0, 'mahamandal': 1, 'state': 2, 'central': 3, 'unknown': 4}


@dataclass
class ToolResults:
    messages: list[ToolMessage]
    profile: dict[str, Any]
    schemes: dict[str, dict[str, Any]] = field(default_factory=dict)  # ID -> name and URL, for citations.


class ToolError(ValueError):
    """A mistake the model can correct. The message is sent back to it."""


def _priority(row: dict[str, Any], district: str | None) -> int:
    """Government order. A scheme of one district gets no priority while the user's district is unknown."""
    if row['implementing_district'] and not district:
        return len(_PRIORITY)
    return _PRIORITY[row['government_level']]


def _pick(rows: list[dict[str, Any]], checks: dict[int, dict], district: str | None) -> list[tuple[dict, list[dict]]]:
    """The most relevant schemes, each with the others of the same name, in government order."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if checks.get(row['id'], {}).get('status') != 'not_eligible':
            groups.setdefault(' '.join(row['english_name'].lower().split()), []).append(row)
    best = list(groups.values())[:SEARCH_RESULTS]
    best.sort(key=lambda group: _priority(group[0], district))  # Stable, so relevance decides within a level.
    return [(group[0], group[1:]) for group in best]


class Toolset:
    def __init__(self, engine: AsyncEngine, embedder: Embedder):
        self._engine = engine
        self._embedder = embedder

    async def run(self, calls: list[ToolCall], profile: dict[str, Any], language: str) -> ToolResults:
        """Profile updates come first so that the other calls, which run in parallel, can use them."""
        results = ToolResults([], dict(profile))
        parsed: list[BaseModel | str] = []
        for call in calls:
            try:
                parsed.append(TOOLS[call['name']].model_validate(call['args']))
            except KeyError:
                parsed.append(f'Unknown tool. Use one of: {", ".join(TOOLS)}')
            except ValidationError as exc:
                parsed.append('; '.join(f'{".".join(map(str, e["loc"]))}: {e["msg"]}' for e in exc.errors()))
        answers: dict[int, Any] = {
            index: self._update_profile(args, results) for index, args in enumerate(parsed)
            if isinstance(args, UpdateUserProfile)
        }
        others = [index for index in range(len(parsed)) if index not in answers]
        found = await asyncio.gather(*(self._read(parsed[index], results, language) for index in others))
        answers.update(zip(others, found, strict=True))
        for index, call in enumerate(calls):
            content = json.dumps(answers[index], ensure_ascii=False, separators=(',', ':'))
            results.messages.append(ToolMessage(content, tool_call_id=call['id'], name=call['name']))
        return results

    async def _read(self, args: BaseModel | str, results: ToolResults, language: str) -> Any:
        if isinstance(args, str):
            return {'error': args}
        try:
            if isinstance(args, SearchSchemes):
                return await self._search(args, results, language)
            return await self._details(args, results, language)
        except ToolError as exc:
            return {'error': str(exc)}

    @staticmethod
    def _update_profile(args: UpdateUserProfile, results: ToolResults) -> dict[str, Any]:
        rejected = {}
        for fact in args.facts:
            if not fact.value.strip():
                results.profile.pop(fact.name, None)
                continue
            try:
                results.profile[fact.name] = parse_fact(fact.name, fact.value)
            except ValueError as exc:
                rejected[fact.name] = str(exc)
        return {'rejected': rejected} if rejected else {'saved': True}

    async def _search(self, args: SearchSchemes, results: ToolResults, language: str) -> dict[str, Any]:
        profile = results.profile
        district = profile.get('district')
        if args.district and not (district := find_district(args.district)):
            raise ToolError('district is not a district of Maharashtra; use its English name')
        check = args.personalized and bool(profile)
        rows = await search(
            self._engine, self._embedder, args.query, SearchFilters(district, args.government_level), language, check
        )
        checks = {row['id']: check_eligibility(row, profile) for row in rows} if check else {}
        picked = _pick(rows, checks, district)
        for best, similar in picked:
            for row in (best, *similar):
                results.schemes[str(row['id'])] = {'name': row['name'], 'url': row['url']}
        answer: dict[str, Any] = {'schemes': [format_match(best, checks.get(best['id']), similar) for best, similar in picked]}
        if checks and (dropped := sum(result['status'] == 'not_eligible' for result in checks.values())):
            answer['removed_as_not_eligible'] = dropped
        if not district:
            answer['note'] = "User's district is unknown, so local schemes are ranked last."
        return answer

    async def _details(self, args: GetSchemeDetails, results: ToolResults, language: str) -> dict[str, Any]:
        rows = await fetch_details(self._engine, args.scheme_ids, args.sections, language)
        for row in rows:
            results.schemes[str(row['id'])] = {'name': row['name'], 'url': row['url']}
        answer: dict[str, Any] = {'schemes': [format_details(row, args.sections, results.profile) for row in rows]}
        if missing := set(args.scheme_ids) - {row['id'] for row in rows}:
            answer['unknown_ids'] = sorted(missing)
        return answer
