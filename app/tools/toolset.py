"""Runs the tool calls of one model reply."""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import ToolCall, ToolMessage
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import LEVEL_BONUS, SEARCH_RESULTS
from app.embeddings.model import Embedder
from app.retrieval.details import fetch_details
from app.retrieval.search import SearchFilters, search
from app.schemas.profile import parse_fact
from app.tools.definitions import TOOLS, GetSchemeDetails, SearchSchemes, UpdateUserProfile
from app.tools.eligibility import check_eligibility
from app.tools.formatting import format_details, format_match
from app.utils.districts import find_district


@dataclass(frozen=True)
class Context:
    """What the tools need to know about the conversation so far."""

    shown: frozenset[int] = frozenset()  # Schemes named in earlier replies.
    known: frozenset[int] | None = None  # Schemes whose details may be read. None allows all.
    last_search: dict[str, Any] | None = None  # Arguments that "show more" repeats.
    wants_more: bool = False  # The user's own words ask for other schemes, whatever the model passes.


@dataclass
class ToolResults:
    messages: list[ToolMessage]
    profile: dict[str, Any]
    schemes: dict[str, dict[str, Any]] = field(default_factory=dict)  # ID -> name and URL, for citations.
    last_search: dict[str, Any] | None = None


class ToolError(ValueError):
    """A mistake the model can correct. The message is sent back to it."""


def _score(row: dict[str, Any], district: str | None) -> float:
    """Relevance plus the local bonus, which district schemes get only once the user's district is known."""
    local = row['government_level'] == 'zilla_parishad' or row['implementing_district']
    bonus = 0 if local and not district else LEVEL_BONUS[row['government_level']]
    return float(row['score']) * (1 + bonus)


def _pick(rows: list[dict[str, Any]], checks: dict[int, dict], district: str | None) -> list[tuple[dict, list[dict]]]:
    """The best schemes, each with the others of the same name."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(rows, key=lambda row: _score(row, district), reverse=True):
        if checks.get(row['id'], {}).get('status') != 'not_eligible':
            groups.setdefault(' '.join(row['english_name'].lower().split()), []).append(row)
    return [(group[0], group[1:]) for group in list(groups.values())[:SEARCH_RESULTS]]


def _search_arguments(args: SearchSchemes, last: dict[str, Any] | None) -> dict[str, Any]:
    """For `more`, the last search with the user's changes. The eligibility check is never dropped on the way."""
    given = args.model_dump(exclude={'more'}, exclude_none=True)
    if args.more and last:
        given = {**last, **given, 'personalized': args.personalized or last['personalized']}
    if not given.get('query'):
        raise ToolError('query is required, because there is no earlier search to continue')
    return given


class Toolset:
    def __init__(self, engine: AsyncEngine, embedder: Embedder):
        self._engine = engine
        self._embedder = embedder

    async def run(
        self, calls: list[ToolCall], profile: dict[str, Any], language: str, context: Context = Context()
    ) -> ToolResults:
        """Profile updates come first so that the other calls, which run in parallel, can use them."""
        results = ToolResults([], dict(profile), last_search=context.last_search)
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
        found = await asyncio.gather(*(self._read(parsed[index], results, language, context) for index in others))
        answers.update(zip(others, found, strict=True))
        for index, call in enumerate(calls):
            content = json.dumps(answers[index], ensure_ascii=False, separators=(',', ':'))
            results.messages.append(ToolMessage(content, tool_call_id=call['id'], name=call['name']))
        return results

    async def _read(self, args: BaseModel | str, results: ToolResults, language: str, context: Context) -> Any:
        if isinstance(args, str):
            return {'error': args}
        try:
            if isinstance(args, SearchSchemes):
                return await self._search(args, results, language, context)
            # The model sometimes takes the position in its list, such as 1, for the ID. That is another real scheme.
            if context.known is not None and (wrong := set(args.scheme_ids) - context.known):
                raise ToolError(
                    f'{sorted(wrong)} did not come from a search. Use the number in the [#ID] mark, not the position in '
                    'a list, or search for the scheme by name'
                )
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

    async def _search(
        self, args: SearchSchemes, results: ToolResults, language: str, context: Context
    ) -> dict[str, Any]:
        profile = results.profile
        wanted = _search_arguments(args, context.last_search)
        more = args.more or context.wants_more
        district = profile.get('district')
        if wanted.get('district') and not (district := find_district(wanted['district'])):
            raise ToolError('district is not a district of Maharashtra; use its English name')
        results.last_search = wanted
        check = wanted['personalized'] and bool(profile)
        filters = SearchFilters(district, wanted.get('government_level'), tuple(context.shown) if more else ())
        rows = await search(self._engine, self._embedder, wanted['query'], filters, language)
        checks = {row['id']: check_eligibility(row, profile) for row in rows} if check else {}
        picked = _pick(rows, checks, district)
        for best, similar in picked:
            for row in (best, *similar):
                results.schemes[str(row['id'])] = {'name': row['name'], 'url': row['url']}
        answer: dict[str, Any] = {'schemes': [format_match(best, checks.get(best['id']), similar) for best, similar in picked]}
        if checks and (dropped := sum(result['status'] == 'not_eligible' for result in checks.values())):
            answer['removed_as_not_eligible'] = dropped
        if not picked:
            answer['note'] = 'No further schemes found.' if more else 'No schemes found.'
        elif not district:
            answer['note'] = "User's district is unknown. A scheme with only_in_district is for that district alone."
        return answer

    async def _details(self, args: GetSchemeDetails, results: ToolResults, language: str) -> dict[str, Any]:
        rows = await fetch_details(self._engine, args.scheme_ids, args.sections, language)
        for row in rows:
            results.schemes[str(row['id'])] = {'name': row['name'], 'url': row['url']}
        answer: dict[str, Any] = {'schemes': [format_details(row, args.sections, results.profile) for row in rows]}
        if missing := set(args.scheme_ids) - {row['id'] for row in rows}:
            answer['unknown_ids'] = sorted(missing)
        return answer
