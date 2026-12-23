from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Evidence(StrictModel):
    source_field: str
    quote: str = Field(min_length=1)


class Condition(StrictModel):
    field: str
    operator: Literal[
        'eq', 'neq', 'gt', 'gte', 'lt', 'lte', 'in', 'not_in', 'between', 'exists', 'manual_review'
    ]
    value: str | int | float | bool | list[str] | list[int] | list[float] | None = None
    unit: str | None = None
    evidence: Evidence


class RuleGroup(StrictModel):
    logic: Literal['all', 'any']
    conditions: list[Condition]


class UnresolvedCondition(StrictModel):
    category: Literal['eligibility', 'participation', 'completion', 'exclusion', 'preference', 'other']
    summary: str = Field(min_length=1)
    evidence: Evidence


class Rules(StrictModel):
    logic: Literal['all', 'any']
    groups: list[RuleGroup]
    unresolved_conditions: list[UnresolvedCondition]


class Benefit(StrictModel):
    benefit_type: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    fixed_amount: float | None = None
    min_amount: float | None = None
    max_amount: float | None = None
    currency: str | None = None
    payment_frequency: Literal[
        'one_time', 'monthly', 'quarterly', 'annual', 'per_year', 'as_needed', 'unknown'
    ] | None = None
    subsidy_percentage: float | None = None
    interest_rate: float | None = None
    interest_rate_period: Literal['per_annum', 'per_month', 'flat', 'unknown'] | None = None
    repayment_duration_months: int | None = None
    moratorium_duration_months: int | None = None
    max_funding_limit: float | None = None
    promoter_contribution_percentage: float | None = None
    applicable_beneficiary_group: str | None = None
    conditions: str | None = None
    non_financial_benefits: list[str] | None = None
    evidence: Evidence

    @model_validator(mode='after')
    def normalize_amounts(self) -> 'Benefit':
        if (
            self.fixed_amount is None
            and self.min_amount is not None
            and self.max_amount is not None
            and self.min_amount == self.max_amount
        ):
            self.fixed_amount = self.min_amount
            self.min_amount = None
            self.max_amount = None
        elif self.fixed_amount is not None:
            self.min_amount = None
            self.max_amount = None
        return self


class Document(StrictModel):
    name: str = Field(min_length=1)
    required: bool | None = None
    condition: str | None = None


class Step(StrictModel):
    step_order: int = Field(ge=1)
    step_type: Literal['application', 'conditional', 'post_application', 'approval', 'disbursement']
    instruction: str = Field(min_length=1)
    condition: str | None = None


class ApplicationInfo(StrictModel):
    application_mode: Literal['online', 'offline', 'email', 'hybrid', 'unknown']
    contact_email: str | None = None
    contact_info: str | None = None
    steps: list[Step] | None = None


class Geography(StrictModel):
    coverage_type: Literal['national', 'state', 'district', 'other', 'unknown']
    states: list[str]
    districts: list[str]
    implementation_locations: list[str]
    district_specific: bool
    evidence: Evidence | None = None


class Translation(StrictModel):
    scheme_name: str = Field(min_length=1)
    authority_name: str | None = None
    summary: str | None = None
    description: str | None = None
    beneficiary_description: str | None = None
    eligibility_description: str | None = None
    exclusion_description: str | None = None
    benefits_description: str | None = None
    documents_description: str | None = None
    application_instructions: str | None = None
    search_text: str = Field(min_length=1)


class Scheme(StrictModel):
    row_key: str
    language_code: Literal['en', 'mr']
    government_level: Literal['zilla_parishad', 'mahamandal', 'state', 'central', 'unknown']
    authority_name: str | None = None
    categories: list[str]
    beneficiary_types: list[str]
    tags: list[str]
    geographical_coverage: Geography
    eligibility_rules: Rules | None = None
    exclusion_rules: Rules | None = None
    preference_rules: Rules | None = None
    benefit_details: list[Benefit] | None = None
    required_documents: list[Document] | None = None
    application_details: ApplicationInfo | None = None
    scheme_status: Literal['active', 'inactive', 'archived', 'unknown']
    application_status: Literal['open', 'closed', 'upcoming', 'unknown']
    translation: Translation
    warnings: list[str]


class Batch(StrictModel):
    records: list[Scheme]
