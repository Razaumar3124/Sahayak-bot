# Decisions, Risks and Dependencies

## 1. Pending decisions

"Blocks" shows the first step that cannot finish without the decision.

| # | Decision | Recommendation | Blocks |
| --- | --- | --- | --- |
| 1 | Run the migration | Code is ready and tested on a copy. Follow [Database migration](Database-Migration.md) | Everything below |
| 2 | Which schemes may the bot show, given none are reviewed? | The 113 rows with no eligibility or benefits are hidden from search until this is confirmed. Show the rest with a "please verify" note and official link | Pilot |
| 3 | Who reviews schemes? | Name one owner. Start with ZP and Mahamandal schemes, which rank highest | Pilot |
| 4 | Approved category, beneficiary and benefit lists | Start from the myScheme categories already in `source_content`. Only singular/plural spellings are merged so far | Filters |
| 5 | How should a central or state scheme listed by a ZP be ranked? | Keep `government_level` as the scheme's owner, and use the local district only as a tie-breaker | Ranking tool |
| 6 | Source of Marathi text | Raw Marathi files first, translate the gaps | Marathi load |
| 7 | How long to keep conversations and facts | Delete after a fixed period of no use. Until then they stay until deleted through the API | Pilot |
| 8 | Guest or signed-in users | Built for guests: the session ID is the only key. Decide before real users share personal facts | Pilot |
| 9 | Voice support | After the text version works | – |
| 10 | Hosting and security | Decide before the pilot | Deployment |

**Recently finalized:** the embedding model is `intfloat/multilingual-e5-small`. See [Search and embeddings](Search-and-Embeddings.md).

## 2. Risks

| Risk | Impact | Response |
| --- | --- | --- |
| Unreviewed data gives wrong advice | High | Show the official source, say "preliminarily eligible", and review the highest-priority schemes first |
| Marathi load creates duplicates or resets reviews | High | Handled in the loader; it refuses unclear matches |
| Wrong English–Marathi pairs in ZP data | High | Check ZP pairs before loading |
| `reset-db` run on the live database | High | Not carried over to this project. Do not run the old project's `reset-db` or loader against the migrated database |
| District filter hides valid schemes | Medium | Fill `implementing_district`; keep unknowns visible |
| Outdated or closed schemes | Medium | Hide inactive ones; tell users to confirm dates |
| Dead links | Medium | Exclude the failed links already recorded; recheck regularly |
| Text over the 512-token limit is cut off | Low | Check token counts before generating |
| Missing `query: ` or `passage: ` prefix lowers search quality | Medium | Add prefixes in one place and test it |
| Agent translates a Marathi question badly, so the search misses | Medium | Test on real Marathi questions |
| Weak Marathi keyword search | Medium | Rely more on vector search; test before launch |
| `gpt-4o-mini` is retired by Azure on [14 April 2027](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-retirement-schedule) | High | Choose and test a replacement before then. Reasoning models such as gpt-5-mini reject the `temperature` setting, so remove `LLM_TEMPERATURE` when switching. An automatic upgrade by Azure would cause the same failure |
| No limit on requests, so anyone can use up the Azure OpenAI quota | High | Add rate limiting before the API is public |
| Session locks work only inside one server process | Low | Run one process, or move the lock to PostgreSQL |
| Personal data such as income and category in profiles | High | Store only what is needed, allow deletion, keep it out of logs and traces |

## 3. Dependencies

| Work | Depends on |
| --- | --- |
| Schema migration | Running it on the real database |
| Embeddings | Final scheme text |
| Hybrid search | Embeddings and generated search vectors |
| Agent and ranking | Working search and the ranking decision |
| Marathi | Common ID, separate load path and checked pairs |

## 4. Definition of ready for the English pilot

- [ ] Migration run on the real database
- [ ] The 113 weak rows checked
- [ ] Embeddings and search vectors present for every scheme shown
- [ ] Search tested on the agreed question set
- [ ] Every recommendation shows a scheme ID and official link from the database
- [ ] Missing eligibility leads to "manual verification required"
