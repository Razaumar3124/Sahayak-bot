"""Centralized registry of canonical profile fields and comparison operators."""

SUPPORTED_OPERATORS = {
    'eq',
    'neq',
    'gt',
    'gte',
    'lt',
    'lte',
    'in',
    'not_in',
    'between',
    'exists',
    'manual_review',
}

PROFILE_FIELDS = {
    # Applicant demographics & socio-economic status
    'applicant.age',
    'applicant.gender',
    'applicant.category',
    'applicant.occupation',
    'applicant.employment_status',
    'applicant.residence_state',
    'applicant.residence_district',
    'applicant.residence_type',
    'applicant.annual_income_inr',
    'applicant.bpl_status',
    'applicant.marital_status',
    'applicant.is_widow',
    'applicant.is_orphan',
    'applicant.disability_percent',
    'applicant.previous_subsidy',
    # Household
    'household.annual_income_inr',
    'household.bpl_status',
    'household.landholding_hectares',
    # Education & scholarships
    'education.level',
    'education.course',
    'education.status',
    'education.graduation_date',
    'education.years_since_completion',
    'education.marks_percent',
    'education.institution_type',
    # Business, MSME & entrepreneurship
    'business.sector',
    'business.stage',
    'business.legal_type',
    'business.registration.udyam',
    'business.sc_ownership_percent',
    'business.ownership_duration_months',
    'business.management_control_sc',
    'business.is_innovative_startup',
    'business.incubator_supported',
    'business.has_patent',
    # Project
    'project.investment_inr',
    'project.sector',
    'project.state',
    'project.district',
    # Organizations & SHGs
    'organization.type',
    'organization.composition',
    'organization.is_registered',
    'organization.member_count',
    'organization.women_member_percent',
    # Agriculture
    'agriculture.land_area_hectares',
    'agriculture.land_state',
    'agriculture.land_district',
    'agriculture.crop_type',
    'agriculture.irrigation_type',
    'agriculture.farmer_category',
    # Housing
    'housing.owns_pucca_house',
    'housing.land_available',
    # Fallback when no structured field applies
    'manual_review',
}
