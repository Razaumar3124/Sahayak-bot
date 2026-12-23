"""Reads only the requested sections of chosen schemes."""

from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.retrieval.search import RULE_COLUMNS, SOURCE_URL

Section = Literal['overview', 'eligibility', 'benefits', 'documents', 'application']


def _translated(*names: str) -> tuple[str, ...]:
    """The user's language, or English where that text is missing."""
    return tuple(f'coalesce(local.{name}, en.{name}) AS {name}' for name in names)


_COLUMNS: dict[str, tuple[str, ...]] = {
    'overview': _translated('summary', 'description', 'beneficiary_description'),
    'eligibility': (
        *_translated('beneficiary_description', 'eligibility_description', 'exclusion_description'),
        's.preference_rules', 's.implementing_district', *RULE_COLUMNS,
    ),
    'benefits': (*_translated('benefits_description'), 's.benefit_details'),
    'documents': (*_translated('documents_description'), 's.required_documents'),
    'application': (*_translated('application_instructions'), 's.application_details'),
}


async def fetch_details(
    engine: AsyncEngine, scheme_ids: list[int], sections: list[Section], language: str = 'en'
) -> list[dict[str, Any]]:
    # A dictionary because sections share some columns.
    columns = ', '.join(dict.fromkeys(column for section in sections for column in _COLUMNS[section]))
    statement = text(f"""
        SELECT s.id, s.government_level, s.scheme_status, s.application_status,
               coalesce(local.scheme_name, en.scheme_name) AS name,
               coalesce(local.authority_name, en.authority_name, s.authority_name) AS authority,
               {columns}, ({SOURCE_URL}) AS url
        FROM schemes s
        JOIN scheme_translations en ON en.scheme_id = s.id AND en.language_code = 'en'
        LEFT JOIN scheme_translations local ON local.scheme_id = s.id AND local.language_code = :language
            AND local.language_code <> 'en'
        WHERE s.id = ANY(:ids) AND s.review_status <> 'rejected'
        ORDER BY array_position(CAST(:ids AS bigint[]), s.id)
    """)
    async with engine.connect() as conn:
        rows = await conn.execute(statement, {'ids': scheme_ids, 'language': language})
        return [dict(row) for row in rows.mappings()]
