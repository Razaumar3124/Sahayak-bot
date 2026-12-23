# Database Schema Recommendations

Column decisions for the scheme tables. **Status:** implemented in code and tested on a copy of the data; not yet applied to the real database. To apply it, follow [Database migration](Database-Migration.md). See [Data analysis](Data-Analysis.md) for the evidence.

**Actions:** *Retain* = no change · *Modify* = keep, but change content or type · *Remove* = drop · *Add* = new

## 1. Changes at a glance

| Table | Remove | Modify | Add |
| --- | --- | --- | --- |
| `schemes` | `schema_version`, `last_verified_at` | `categories`, `beneficiary_types`, `benefit_types`, `application_details`, empty JSON values | `implementing_district` |
| `scheme_sources` | `source_type`, `source_metadata` | – | `common_scheme_id` |
| `scheme_translations` | – | `search_vector` | – |

## 2. `schemes`: facts stored once

| Column | Action | Reason |
| --- | --- | --- |
| `id` | Retain | Primary key |
| `identity_key` | Retain | Prevents the same scheme being loaded twice |
| `government_level` | Retain | Drives priority ranking. Review the 3 unknown and 23 inconsistent names |
| `authority_name` | Retain | Canonical English name. The translation table holds the display name, and the two differ in 150 rows |
| `categories` | Modify | **Done:** singular and plural spellings merged. **Pending:** map to one short approved list |
| `beneficiary_types` | Modify | **Done:** 220 singular/plural pairs merged. **Pending:** map to an approved list |
| `benefit_types` | Modify | **Done:** singular and plural spellings merged. **Pending:** map to a short list such as loan, subsidy, scholarship, training. Full detail stays in `benefit_details` |
| `tags` | Retain | Useful as extra search terms. Do not filter on it |
| `geographical_coverage` | Retain | Where applicants must live. Different from the district running the scheme |
| `implementing_district` | **Add** | The Zilla Parishad running the scheme. Can be filled for all 515 ZP rows from `source_content`; empty for others |
| `eligibility_rules` | Retain | Needed for eligibility checks |
| `exclusion_rules` | Retain | Needed to rule schemes out; filled for 368 |
| `preference_rules` | Retain | Useful for ranking, never for rejecting; filled for 223 |
| `benefit_details` | Retain | Amounts, subsidy percentages and loan terms |
| `required_documents` | Retain | Used by the documents tool |
| `application_details` | Modify | The plain `extracted_urls` list becomes `links`, each with a label, URL and status. `failed` means the scraper could not open it; `unchecked` means no failure was recorded. Keep `application_url` for real apply links |
| `review_notes` | Retain | Holds 3,123 warnings and the ID of the main source. Internal only |
| `scheme_status` | Retain | Hides inactive schemes |
| `application_status` | Retain | Mostly unknown today, but needed once deadlines are tracked |
| `review_status` | Retain | Controls what the bot may show |
| `schema_version` | **Remove** | Always `2`. The version is already part of `input_hash`, so changes are still detected. Loader dependency: section 5 |
| `last_verified_at` | **Remove** | Duplicates the column in `scheme_sources`, where checking actually happens. No code uses it |
| `created_at`, `updated_at` | Retain | Audit |

All JSON columns: store missing values as database `NULL` instead of JSON `null`.

## 3. `scheme_sources`: evidence, one row per source and language

| Column | Action | Reason |
| --- | --- | --- |
| `id`, `scheme_id` | Retain | Keys. A Marathi source becomes a second row for the same scheme |
| `source_key` | Retain | Identifies the raw file and row |
| `common_scheme_id` | **Add** | Links English and Marathi versions. Store it with the dataset name, because the same number is reused across files (91 clashes) |
| `input_hash` | Retain | Detects changed source rows |
| `language_code` | Retain | Needed for Marathi |
| `source_url` | Retain | Official page; filled for all rows |
| `source_title` | Retain | The only copy of the original title before clean-up |
| `government_resolution_number` | Retain | Empty in English, but two raw Marathi rows have a value |
| `source_content` | Retain | Evidence for quotes and re-extraction. About 6.6 MB; never load it in normal searches |
| `verification_status`, `last_verified_at` | Retain | Empty or pending now, but needed for the "verified official sources" rule |
| `source_type` | **Remove** | Filled in 17 rows with mixed meanings (a department, a website, a GR). `source_url` already shows the origin |
| `source_metadata` | **Remove** | Holds only file name and line number. `source_key` already identifies the row |
| `created_at`, `updated_at` | Retain | Audit |

## 4. `scheme_translations`: text, one row per scheme and language

| Column | Action | Reason |
| --- | --- | --- |
| `id`, `scheme_id`, `language_code` | Retain | Keys. The unique rule (`scheme_id`, `language_code`) is what makes Marathi simple to add |
| `source_id` | Retain | Shows which source the text came from |
| `scheme_name`, `authority_name`, `summary`, `description` | Retain | Display and search text |
| `beneficiary_description`, `eligibility_description`, `exclusion_description`, `benefits_description`, `documents_description`, `application_instructions` | Retain | Readable text per language. Some are empty because the source has no such information |
| `search_text` | Retain | Clean keywords; filled for every row |
| `search_vector` | Modify | Let PostgreSQL generate it from the text, so it can never be out of date |
| `embedding` | Retain | Empty until embeddings are generated. 384 wide, which matches multilingual-e5-small |
| `embedding_model` | Retain | Shows which model produced the vector: `intfloat/multilingual-e5-small` |
| `embedding_input_hash` | Retain | Shows when text changed and the vector must be rebuilt |
| `translation_status` | Retain | Lets Marathi be reviewed separately from English |
| `created_at`, `updated_at` | Retain | Audit |

## 5. How dependencies were handled

| Change | Handling |
| --- | --- |
| Remove `schema_version` | The loader no longer uses it. The version stays inside `input_hash`, so existing hashes remain valid |
| Remove `source_type`, `source_metadata` | The loader no longer writes them |
| Generated `search_vector` | PostgreSQL fills it; the loader never writes it |
| New columns | The migration fills them: district from `source_content`, common ID from `migrations/data/common_scheme_ids.csv`, built from the raw English CSVs |
| Status columns | Only known values are accepted. Reviews use `pending_review`, `approved` or `rejected`; sources use `pending`, `verified` or `failed` |
| Any later change | Add a new Alembic migration. `reset-db` and table creation from code were not carried over |

## 6. Target relationships

```mermaid
erDiagram
    schemes ||--o{ scheme_translations : "one per language"
    schemes ||--o{ scheme_sources : "one or more"
    scheme_sources |o--o{ scheme_translations : "text taken from"
    users ||--o| user_profiles : has
    users ||--o{ conversations : has
    users ||--o{ application_progress : tracks
    schemes ||--o{ application_progress : "applied for"
```

The user, profile, conversation and progress tables are **planned**; their columns are pending. LangGraph creates and manages its own checkpoint tables, so keep them out of Alembic.

## 7. Indexes

| Index | Status |
| --- | --- |
| Existing keys, foreign keys and GIN on `search_vector` | Retain |
| `implementing_district` | Add with the column |
| `common_scheme_id` | Add; not unique, because two values repeat in the English files |
| Vector index on `embedding` | Not needed now. See [Search and embeddings](Search-and-Embeddings.md) |
