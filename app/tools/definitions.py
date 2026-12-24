"""What the model sees: tool names, descriptions and arguments. Kept short because it is sent with every call."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config import MAX_DETAIL_SCHEMES
from app.retrieval.details import Section
from app.schemas.profile import FactName


class SearchSchemes(BaseModel):
    """Find government schemes. Returns IDs with benefits and main conditions."""

    model_config = ConfigDict(title='search_schemes')

    query: str | None = Field(None, min_length=2, max_length=300, description=(
        'Three to six English key terms: need, beneficiary and sector, such as "farmer drip irrigation subsidy". '
        'Required unless more=true'
    ))
    more: bool = Field(False, description=(
        'True when the user wants other or additional schemes. Repeats the last search without those already shown; '
        'pass only what the user changed'
    ))
    personalized: bool = Field(
        False, description="True to recommend for this user: checks eligibility against saved facts and drops failures"
    )
    district: str | None = Field(None, description="Only to override the user's saved district")
    government_level: Literal['zilla_parishad', 'mahamandal', 'state', 'central'] | None = Field(
        None, description='Only if the user asks for one level'
    )

    @model_validator(mode='after')
    def _query_in_english(self) -> 'SearchSchemes':
        if self.query and re.search(r'[\u0900-\u097F]', self.query):
            if not self.more:
                raise ValueError('query must be in English, because the search text is English; translate it')
            self.query = None  # The last search was in English and can be repeated without asking the model again.
        return self


class GetSchemeDetails(BaseModel):
    """Read chosen sections of schemes by ID. `eligibility` also checks the user's saved facts."""

    model_config = ConfigDict(title='get_scheme_details')

    scheme_ids: list[int] = Field(min_length=1, max_length=MAX_DETAIL_SCHEMES, description=f'Up to {MAX_DETAIL_SCHEMES}')
    sections: list[Section] = Field(min_length=1, description='Only the sections needed for the answer')


class Fact(BaseModel):
    name: FactName
    value: str = Field(description=(
        'In English: yes/no, a number, or words. Incomes are yearly rupees. '
        'district: its plain name without Marathi endings, so Nagpurchi or नागपूरची is Nagpur. '
        'gender: female (mahila), male (purush) or transgender. '
        'category: sc, st, obc, vjnt, sbc, ews or general. Empty to forget the fact'
    ))


class UpdateUserProfile(BaseModel):
    """Save every fact the user stated about the applicant, all in one call. Never guess a fact."""

    model_config = ConfigDict(title='update_user_profile')

    facts: list[Fact] = Field(min_length=1)


TOOLS: dict[str, type[BaseModel]] = {
    model.model_config['title']: model for model in (SearchSchemes, GetSchemeDetails, UpdateUserProfile)
}
