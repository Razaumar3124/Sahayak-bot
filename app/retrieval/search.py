"""Hybrid scheme search: vector and keyword results merged by rank in one query."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import SEARCH_CANDIDATES
from app.embeddings.model import Embedder

# Standard constant for Reciprocal Rank Fusion. Scores depend on positions, so the two score types need not match.
RRF_K = 60

_PLAIN_NAME = r"lower(regexp_replace(trim({}.scheme_name), '\s+', ' ', 'g'))"

# Hidden: inactive and rejected schemes, the rows holding neither eligibility nor benefit data, schemes recorded for
# other states only, and excluded schemes together with those of the same name from other bodies.
_VISIBLE = f"""
    s.scheme_status NOT IN ('inactive', 'archived') AND s.review_status <> 'rejected'
    AND (s.eligibility_rules IS NOT NULL OR s.benefit_details IS NOT NULL)
    AND (coalesce(s.geographical_coverage ->> 'states', '[]') = '[]'
         OR s.geographical_coverage ->> 'states' ILIKE '%maharashtra%')
    AND (CAST(:district AS text) IS NULL OR s.implementing_district IS NULL OR s.implementing_district = :district)
    AND (CAST(:level AS text) IS NULL OR s.government_level = :level)
    AND (cardinality(CAST(:exclude AS bigint[])) = 0 OR {_PLAIN_NAME.format('t')} NOT IN (
        SELECT {_PLAIN_NAME.format('x')} FROM scheme_translations x
        WHERE x.language_code = 'en' AND x.scheme_name IS NOT NULL AND x.scheme_id = ANY(:exclude)
    ))
"""

# Search runs on the English rows, which every scheme has. Marathi rows only change what is displayed.
# Any keyword may match: requiring every word would miss most schemes. Rare words count more, so that PMEGP
# outweighs "subsidy", which PostgreSQL's own ranking does not do. There is no vector index
# because comparing all vectors is exact and fast at this size.
_SEARCH = f"""
WITH vector_hits AS (
    SELECT t.scheme_id, row_number() OVER (ORDER BY t.embedding <=> CAST(:embedding AS vector), t.scheme_id) AS position
    FROM scheme_translations t JOIN schemes s ON s.id = t.scheme_id
    WHERE t.language_code = 'en' AND t.embedding IS NOT NULL AND {_VISIBLE}
    ORDER BY position LIMIT :candidates
), words AS (
    SELECT CAST(quote_literal(lexeme) AS tsquery) AS query FROM unnest(to_tsvector('english', :query))
), weighted_words AS (
    SELECT words.query, ln((SELECT count(*) + 1 FROM schemes) / CAST(count(*) AS float)) AS rarity
    FROM words JOIN scheme_translations t ON t.language_code = 'en' AND t.search_vector @@ words.query
    GROUP BY words.query
), keyword_hits AS (
    SELECT t.scheme_id, row_number() OVER (
        ORDER BY sum(word.rarity * ts_rank_cd(t.search_vector, word.query, 1)) DESC, t.scheme_id
    ) AS position
    FROM weighted_words word JOIN scheme_translations t ON t.search_vector @@ word.query
    JOIN schemes s ON s.id = t.scheme_id
    WHERE t.language_code = 'en' AND {_VISIBLE}
    GROUP BY t.scheme_id
    ORDER BY position LIMIT :candidates
), merged AS (
    SELECT scheme_id, sum(1.0 / ({RRF_K} + position)) AS score
    FROM (SELECT * FROM vector_hits UNION ALL SELECT * FROM keyword_hits) hits
    GROUP BY scheme_id ORDER BY score DESC, scheme_id LIMIT :candidates
)
SELECT s.id, s.government_level, s.implementing_district, s.application_status, merged.score,
       coalesce(local.scheme_name, en.scheme_name) AS name,
       coalesce(local.authority_name, en.authority_name, s.authority_name) AS authority,
       coalesce(local.summary, en.summary) AS summary,
       coalesce(local.beneficiary_description, en.beneficiary_description) AS beneficiary_description,
       coalesce(local.eligibility_description, en.eligibility_description) AS eligibility_description,
       coalesce(local.exclusion_description, en.exclusion_description) AS exclusion_description,
       coalesce(local.benefits_description, en.benefits_description) AS benefits_description,
       CASE WHEN coalesce(local.benefits_description, en.benefits_description) IS NULL THEN s.benefit_details END
           AS benefit_details,
       en.scheme_name AS english_name,
       {{rules}},
       ({{source}}) AS url
FROM merged
JOIN schemes s ON s.id = merged.scheme_id
JOIN scheme_translations en ON en.scheme_id = s.id AND en.language_code = 'en'
LEFT JOIN scheme_translations local ON local.scheme_id = s.id AND local.language_code = :language
    AND local.language_code <> 'en'
ORDER BY merged.score DESC, s.id
"""
RULE_COLUMNS = ('s.eligibility_rules', 's.exclusion_rules', 's.geographical_coverage')

# The scheme's own page if it opened when checked, otherwise another link that did.
SOURCE_URL = """
    SELECT link ->> 'url' FROM jsonb_array_elements(coalesce(s.application_details -> 'links', '[]')) link
    WHERE link ->> 'status' <> 'failed'
    ORDER BY (link ->> 'url') IN (SELECT source_url FROM scheme_sources o WHERE o.scheme_id = s.id) DESC LIMIT 1
"""


@dataclass(frozen=True)
class SearchFilters:
    district: str | None = None
    government_level: str | None = None
    exclude: tuple[int, ...] = ()  # Schemes the user has already seen.


async def search(
    engine: AsyncEngine,
    embedder: Embedder,
    query: str,
    filters: SearchFilters = SearchFilters(),
    language: str = 'en',
) -> list[dict[str, Any]]:
    """Up to SEARCH_CANDIDATES schemes, best match first, each with its relevance `score`."""
    embedding = await embedder.embed_query(query)
    statement = text(_SEARCH.format(rules=', '.join(RULE_COLUMNS), source=SOURCE_URL))
    async with engine.connect() as conn:
        rows = await conn.execute(statement, {
            'embedding': str(embedding), 'query': query, 'candidates': SEARCH_CANDIDATES, 'language': language,
            'district': filters.district, 'level': filters.government_level,
            'exclude': list(filters.exclude),
        })
        return [dict(row) for row in rows.mappings()]
