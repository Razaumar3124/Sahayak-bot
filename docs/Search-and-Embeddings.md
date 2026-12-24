# Search and Embeddings

## 1. Recommendation

**Keep PostgreSQL with pgvector.** Store one embedding per scheme and language in the existing `scheme_translations.embedding` column. Do not add a separate vector database or a vector index at this stage.

## 2. Why pgvector is enough

| Measure | English only | English + Marathi |
| --- | --- | --- |
| Vectors | 1,527 | about 3,054 |
| Storage at 384 dimensions | about 2.4 MB | about 4.7 MB |

At this size, PostgreSQL can compare a query with every vector. This is pgvector's default mode and gives [exact results with perfect recall](https://github.com/pgvector/pgvector). A vector index would trade away some accuracy for speed we do not need.

## 3. Options compared

| Factor | PostgreSQL + pgvector | Qdrant | Pinecone |
| --- | --- | --- | --- |
| Fit for about 3,000 vectors | Excellent | Works, more than needed | Works, more than needed |
| Accuracy | Exact by default | Depends more on model and text than on the database | Same |
| Filters and joins with scheme data | Same query | Scheme fields must be copied across | Scheme fields must be copied across |
| Keyword search | Built into PostgreSQL | Needs separate sparse vectors | Needs separate sparse vectors |
| Marathi | Handled by the embedding model | Same | Same |
| Keeping data in sync | Not needed | Needs a sync process | Needs a sync process |
| Cost | No extra service | Free if self-hosted; [free 1 GB cloud tier](https://qdrant.tech/pricing) | [Free starter](https://pinecone.io/pricing); Standard reported at a $50 monthly minimum |
| Maintenance | One database | A second service | A second vendor |
| Large scale | Add an HNSW index when needed | Strong | Strong |

**Reconsider if** the collection grows to hundreds of thousands of vectors, search stays slow after adding an HNSW index, or vector traffic starts to affect the main database. Qdrant would be the first alternative to test, as it can be self-hosted.

## 4. What to embed

| Content | Embed? | Reason |
| --- | --- | --- |
| `scheme_name` + `authority_name` + `summary` + `search_text` | **Yes, as one text** | Short and meaningful. The authority separates same-named schemes from different corporations |
| Full descriptions, eligibility, documents, steps | No | Keeps the embedded text focused, and the longest combined texts exceed the 512-token limit. Read these by scheme ID after search |
| Rules and benefit JSON | No | Used by Python for checks, not for meaning-based search |
| `source_content` | No | Raw, repetitive web text |
| User profiles and chats | No | Looked up directly; also private |

The combined text has a median of 58 words and a maximum of 108. This should fit well within the 512-token limit, but Marathi usually needs more tokens per word. **Check token counts, including the prefix, before generating**, because longer text is cut off without an error.

Do not reuse the embeddings in the raw CSVs. They were made from the old, uncleaned text.

## 5. Embedding model (finalized)

**Model:** [`intfloat/multilingual-e5-small`](https://huggingface.co/intfloat/multilingual-e5-small), used for both English and Marathi.

| Property | Value | What it means for us |
| --- | --- | --- |
| Dimensions | 384 | Matches the existing `VECTOR(384)` column; no migration needed |
| Input limit | 512 tokens | Longer text is cut off |
| Question prefix | `query: ` | Add to every user question before embedding |
| Scheme prefix | `passage: ` | Add to every scheme text before embedding |
| License | MIT | Free to use and run locally |
| Size | 118M parameters, 0.47 GB | Runs on a CPU |

**Rules**

- Add the prefixes in one place, inside `app/embeddings`. The model card warns that leaving them out lowers quality.
- Prefixes are always in English, including for Marathi text. Do not store them in the scheme tables.
- Normalize vectors and compare them with cosine distance.
- Do not use a fixed similarity cut-off. Scores for this model usually fall between 0.7 and 1.0, so only their order is meaningful.
- Save the full model name in `embedding_model`.

**Why not the previous model?** Scores are nDCG@10 × 100 on the Belebele retrieval test, from the [public MTEB results](https://github.com/embeddings-benchmark/results).

| Question → text | MiniLM (previous) | multilingual-e5-small |
| --- | --- | --- |
| English → English | 85.8 | 94.8 |
| Marathi → English | 57.2 | 73.0 |
| Marathi → Marathi | 56.4 | 84.5 |

**Known limit:** Marathi questions over English text are its weakest case, so the agent searches in English (section 6). These are general benchmarks, not scheme questions.

**Before launch:** test with about 150 real questions in English, Marathi and Marathi typed in English letters. Measure how often a correct scheme appears in the top 10.

All vectors must be rebuilt if the model or the prefixes ever change.

## 6. How search will work

```mermaid
flowchart TD
    Q[User question] --> R[Agent rewrites it as search queries]
    R --> F[Hard filters: status and district]
    F --> V[Vector search: top 20]
    F --> K[Keyword search: top 20]
    V --> M[Merge both lists by rank]
    K --> M
    M --> D[Keep one row per scheme]
    D --> E[Eligibility check]
    E --> P[Relevance plus local bonus]
    P --> A[Final schemes]
```

| Topic | Rule |
| --- | --- |
| Merging | Reciprocal Rank Fusion: combines rank positions, so the two score types need not match. The top-20 size is a starting value to tune |
| Status | Hide `inactive` schemes and any rejected in review |
| Other states | Hide schemes recorded only for states other than Maharashtra. Keep those with no state recorded |
| District | For ZP schemes, match `implementing_district`. Always keep schemes where it is empty |
| Unknown coverage | Keep the scheme and tell the user the area is not confirmed |
| Category and beneficiary | Use to improve ranking, not to exclude, until labels are standardized |
| English keywords | PostgreSQL `english` configuration |
| Marathi keywords | PostgreSQL `simple` configuration. PostgreSQL [lists Hindi but not Marathi](https://www.postgresql.org/docs/current/textsearch-dictionaries.html) |
| Marathi question | The agent writes the search in English for both vector and keyword search. This avoids the model's weakest case (73.0 against 94.8) and needs no change when Marathi arrives, because every Marathi row belongs to an English scheme |
| Several keywords | Any may match, because requiring every word would miss most schemes. Rare words count more, so "PMEGP" outweighs "subsidy" |
| Incomplete schemes | The 113 rows with neither eligibility rules nor benefits are hidden from search |
| Reranking model | Not now. Add only if tests show poor ordering |

## 7. When to rebuild an embedding

1. Text changes, so its hash no longer matches `embedding_input_hash`.
2. The model changes, so `embedding_model` no longer matches.
3. A new language row is added.

Run `uv run python -m app.embeddings.generate` after loading. It updates only the rows that need it. The chatbot never creates scheme embeddings while answering; it only embeds the user's question.
