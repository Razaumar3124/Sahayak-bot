# Data and Database Code Analysis

What we found in the three exported CSVs and the existing `sahayak_transformer/app` code. All figures were measured on the exports dated 21 December 2026, before the [migration](Database-Migration.md). It describes the old code; the issues in section 5 are fixed in this project's loader.

Related: [Architecture](Architecture.md) · [Database schema](Database-Schema.md) · [Search and embeddings](Search-and-Embeddings.md) · [Marathi integration](Marathi-Integration.md) · [Decisions and risks](Decisions-and-Risks.md)

## 1. Summary

- The three-table design is sound. Keep it. It already supports two languages.
- The English data is complete and consistent: 1,527 schemes, each with one source and one translation row, and no broken links between tables.
- Nothing has been reviewed yet, and no embeddings or search vectors exist.
- The existing loader is **not ready for Marathi**. Section 5 explains why.
- The raw files contain an ID that links English and Marathi rows, but the database does not store it.

## 2. How the existing system works

```mermaid
flowchart LR
    A[Raw scheme CSVs] --> B[Read and clean rows]
    B --> C[LLM extracts structured JSON]
    C --> D[Validate schema and quotes]
    D --> E[Person confirms insert]
    E --> F[(schemes, scheme_sources, scheme_translations)]
```

| Step | Code | What it does |
| --- | --- | --- |
| Read | `input.py` | Cleans fields, builds a row key (`file:id`), an identity key and a hash |
| Extract | `agent_pipeline.py` | Claude Code produces JSON, two rows per call |
| Validate | `gemini.py` (`validate_batch`), `schemas.py` | Checks structure, and that every evidence quote exists in the source |
| Load | `agent_load.py`, `db.py` (`save`) | Inserts new rows after typed confirmation and skips rows already loaded |

An older path (`cli.py`) does the same with Gemini and writes directly to the database. The project README describes only that path. The exported data came from the Claude path: all 1,527 rows match its output files.

**Relationships:** one scheme has many sources and many translations. Each translation points to its source. Only one translation per scheme and language is allowed.

**Existing indexes:** primary keys; unique `identity_key`, `source_key` and (`scheme_id`, `language_code`); foreign-key indexes; `government_level`; and a GIN index on `search_vector`. There is no index on `embedding`.

## 3. Data overview

| Raw file | Schemes loaded | Government level assigned |
| --- | --- | --- |
| Maharashtra | 831 | 735 central, 96 state |
| Mahamandal | 181 | 110 mahamandal, 69 state, 2 central |
| Zilla Parishad | 515 | 445 zilla_parishad, 40 state, 27 central, 3 unknown |
| **Total** | **1,527** | 764 central, 445 ZP, 205 state, 110 mahamandal, 3 unknown |

The raw English files hold 1,532 rows. The five not loaded are test entries pointing to google.com, so leaving them out was correct.

## 4. Data findings

| # | Finding | Evidence | Why it matters |
| --- | --- | --- | --- |
| 1 | No row is reviewed | All rows are `pending_review` or `pending` | A bot that serves only approved schemes would return nothing |
| 2 | District is lost for many ZP schemes | 294 of 515 ZP rows have no district in `geographical_coverage`, but all 515 have one in `source_content` | District filtering would miss more than half of them |
| 3 | Geographic coverage is often unknown | 878 of 1,527 | "Unknown" must not be treated as "not available here" |
| 4 | Eligibility is only partly structured | 1,237 schemes have eligibility rules, 968 have at least one condition Python can check, 58 are fully structured | Confirms the LLM-assisted eligibility decision |
| 5 | Eligibility is missing | 290 schemes | These need the "manual verification required" response |
| 6 | Some rows may not be real schemes | 113 have neither eligibility nor benefits, e.g. "Agriculture Department" | They would pollute search results |
| 7 | There is no direct application link | `application_url` is empty for all 1,527; 684 are marked online or hybrid | The bot can link to an official page, but cannot call it an "apply" link |
| 8 | Broken links are mixed with good ones | 459 of 4,369 `extracted_urls` had already failed validation (292 schemes) | The bot could show dead links |
| 9 | Labels are not standardized | 342 distinct categories, 1,592 beneficiary types, 1,742 benefit types; both `student` and `students` exist | Exact-match filters would miss results |
| 10 | Many names repeat | 66 names cover 214 rows | Most are separate schemes from different corporations or districts, so do not merge by name |
| 11 | Few true duplicates | 4 extra rows share name, authority and district; rows 1449 and 1450 have identical source content | Small manual clean-up |
| 12 | Same scheme name, different government level | 23 of the 66 repeated names | Affects priority ranking |
| 13 | Opening status is mostly unknown | `application_status` is `unknown` for 1,467 | The bot must ask users to confirm that applications are open |

## 5. Database code findings

| # | Issue | Where | Effect |
| --- | --- | --- | --- |
| 1 | Loading Marathi would mark reviewed schemes as unreviewed | `db.py` 297–307 | Any difference from the English facts is logged as a conflict and resets `review_status` |
| 2 | Marathi rows cannot attach to 717 of the schemes | `input.py` 160–168 | Only myScheme links match automatically. Reviewed mappings create a new `reviewed:` key, which never matches the stored `legacy:` key, so duplicate schemes would be created |
| 3 | The English–Marathi ID is dropped | `input.py` 13–46 | `common_scheme_id` / `common_id` is not in the list of kept fields |
| 4 | Empty JSON is stored as JSON `null`, not database `NULL` | `db.py` 50–62 | `IS NULL` checks miss these rows, e.g. all 290 schemes without eligibility rules |
| 5 | Failed links are collected as normal links | `input.py` 70–79, `agent_urls.py` 19–22 | Cause of data finding 8 |
| 6 | Link labels are discarded on load | `agent_load.py` 35 | Labels such as "Guidelines" survive only inside `source_content` |
| 7 | `reset-db` drops the scheme tables with `CASCADE` | `db.py` 144–148 | Would also remove constraints on future chatbot tables that refer to schemes, and may change scheme IDs |
| 8 | Tables are created by code, not migrations | `db.py` 136–141 | Will conflict with Alembic unless one of them owns the schema |

## 6. What already works well

- Every fact used for eligibility and benefits carries a quote from the source.
- Source rows are hashed, so changed rows can be detected.
- Loading is safe to repeat and never overwrites existing rows.
- Common facts, language text and source evidence are kept apart.
