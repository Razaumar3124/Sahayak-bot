# **Sahayak Bot — Finalized Architecture & Approach**

Sahayak Bot is a bilingual AI-powered chatbot designed to help citizens, entrepreneurs, businesses and Self-Help Groups (SHGs) discover relevant government schemes, understand eligibility and receive step-by-step application guidance.

Our selected approach is **LangGraph + Agentic RAG + Python Tools + PostgreSQL**.

**Current plan:** launch with English data first, then add Marathi when its text is ready.

### **How to read this document**

| Label | Meaning |
| --- | --- |
| Existing | Already built or already in the database |
| Finalized | Agreed decision |
| Recommended | Proposed after the December 2026 data review; needs approval |
| Pending | Not yet decided |

Unlabelled content is part of the finalized baseline.

### **Related documents**

| Document | Contents |
| --- | --- |
| [Project README](../README.md) | Setup, commands and folder structure |
| [Data analysis](Data-Analysis.md) | Findings from the CSV files and database code |
| [Database schema](Database-Schema.md) | Column-by-column decisions |
| [Database migration](Database-Migration.md) | How to apply the changes safely |
| [Search and embeddings](Search-and-Embeddings.md) | Vector database comparison and search design |
| [Marathi integration](Marathi-Integration.md) | Plan for adding Marathi |
| [Decisions and risks](Decisions-and-Risks.md) | Pending decisions, risks and dependencies |

## **1. Overall architecture**

We will combine intelligent agent-based reasoning with controlled workflows. The agent will understand user requirements, call appropriate tools, analyze results and ask follow-up questions, while LangGraph manages execution and conversation state.

**Core principle:** Use AI for intelligence, LangGraph for orchestration, Python for business logic and PostgreSQL for knowledge and memory.

```mermaid
flowchart TD
    U[User] --> API[FastAPI]
    API --> LG[LangGraph agent]
    LG <--> LLM[Azure OpenAI]
    LG --> T[Python tools]
    T --> DB[(PostgreSQL + pgvector)]
    LG <--> CP[(Saved conversation state)]
    ING[Scheme data loader] --> DB
    EMB[Embedding job] --> DB
```

The data loader (existing) and embedding job (recommended) run separately from the chatbot. The saved conversation state is in the same PostgreSQL server.

## **2. Technology stack**

| Component            | Technology                        | Purpose                                        |
| -------------------- | --------------------------------- | ---------------------------------------------- |
| Programming language | Python                            | Application development                        |
| Backend              | FastAPI                           | Backend APIs                                   |
| Orchestration        | **LangGraph**                     | Agent execution, workflow and state management |
| LLM integration      | LangChain Core                    | Model integration and tool calling             |
| LLM                  | Azure OpenAI (`gpt-4o-mini`)      | Understanding and reasoning                    |
| Database             | PostgreSQL                        | Persistent storage                             |
| ORM                  | SQLAlchemy 2.x                    | Database operations                            |
| Database driver      | Psycopg 3                         | PostgreSQL connectivity                        |
| Vector search        | pgvector                          | Semantic search                                |
| Embedding model      | multilingual-e5-small             | English and Marathi embeddings (384 dimensions) |
| Structured outputs   | Pydantic v2                       | Data validation                                |
| State persistence    | LangGraph PostgreSQL Checkpointer | Persistent workflow state                      |
| Database migrations  | Alembic                           | Schema management                              |
| Package management   | uv                                | Dependency management                          |
| Testing              | Pytest                            | Automated testing                              |
| Observability        | LangSmith (optional)              | Agent tracing and evaluation                   |
| Deployment           | Docker                            | Containerization                               |

The embedding model is `intfloat/multilingual-e5-small`. The LLM is the Azure OpenAI deployment named in `AZURE_OPENAI_DEPLOYMENT_NAME`, called through LangChain's `AzureChatOpenAI`. Only `app/agents/scheme_agent.py` knows the provider.

**Recommended:** no change to this stack. A separate vector database is not needed for about 3,000 vectors.

## **3. Database architecture**

We use a unified database structure that supports both English and Marathi without duplicating common scheme information.

**Existing:** the three scheme tables hold 1,527 English schemes. There are no Marathi rows, embeddings or search vectors yet, and no scheme has been reviewed.

### **Scheme database tables**

The tables exist. The column changes below are implemented as a migration that has not yet been run on the real database.

| Table                 | Responsibility                        |
| --------------------- | ------------------------------------- |
| `schemes`             | Common scheme information stored once |
| `scheme_translations` | English and Marathi scheme content    |
| `scheme_sources`      | Official URLs and source information  |

### **Column changes**

| Action | Columns |
| --- | --- |
| Remove | `schemes.schema_version`, `schemes.last_verified_at`, `scheme_sources.source_type`, `scheme_sources.source_metadata` |
| Add | `schemes.implementing_district`, `scheme_sources.common_scheme_id` |
| Modify | `categories`, `beneficiary_types`, `benefit_types`, `application_details`, `search_vector` |
| Retain | All others, including the three embedding columns |

Reasons are in [Database schema](Database-Schema.md).

### **Multilingual storage example**

| Scheme ID | Language | Scheme name                   |
| --------- | -------- | ----------------------------- |
| 101       | en       | Women Entrepreneurship Scheme |
| 101       | mr       | महिला उद्योजकता योजना         |

Both translations belong to the same scheme ID. Common information and source URLs are stored separately.

### **Data preparation approach**

- Keep column names in English.
- Load English first. Add Marathi later as extra translation and source rows.
- Remove redundant and duplicated information.
- Preserve official URLs and validation information.
- Remove previous embeddings and text search vectors.
- Generate fresh embeddings and search vectors after data transformation.
- Normalize government authority and geographical information.
- Merge singular and plural labels (implemented). Mapping to a short approved list is pending.
- Mark links that already failed (implemented).

## **4. AI agents and tools**

Initially, we will build **one primary agent using LangGraph**, equipped with specialized Python tools.

### **Tools (implemented)**

The eight planned tools became three. Tool descriptions are sent with every model call, and separate tools for documents and steps would need extra calls to answer one question.

| Tool | Responsibility | Planned tools it covers |
| --- | --- | --- |
| `search_schemes` | Finds schemes and returns their benefits and main conditions, so a recommendation needs no second call. With `personalized`, also checks eligibility and removes schemes that fail. With `more`, repeats the last search without the schemes already shown | `search_schemes`, `rank_schemes` |
| `get_scheme_details` | Reads only the chosen sections: overview, eligibility, benefits, documents, application | `get_scheme_details`, `check_eligibility`, `get_required_documents`, `get_application_process` |
| `update_user_profile` | Checks and saves facts | `update_user_profile`. Reading needs no tool: saved facts are added to the prompt |

- Each scheme appears once. Schemes with the same name from different bodies are grouped.
- Text is in the user's language, or English if that is missing.
- Python checks conditions with clear values, such as age. Free-text facts, such as occupation, can confirm a condition but never reject a user. Other conditions are listed for the user to verify.
- Links that failed when checked are left out, and no page is called an "apply" link.

The agent can dynamically decide which tools to call based on the user's requirements.

LangGraph will enforce mandatory validation stages before recommendations are presented.

### **Optional subagents**

| Subagent                   | Responsibility                       |
| -------------------------- | ------------------------------------ |
| Scheme Discovery Agent     | Complex scheme retrieval             |
| Eligibility Analysis Agent | Complex eligibility analysis         |
| Application Guidance Agent | Documents and application procedures |

Subagents can be introduced using LangGraph subgraphs or agent tools if the primary agent struggles with specific tasks. They are not mandatory for the initial version.

## **5. Scheme retrieval strategy**

We will use **Hybrid Search**, combining three mechanisms.

**Vector search**

Understand semantic meaning

**Keyword search**

Match exact words and terms

**Metadata filters**

District, authority and category

**Recommended:** use only status and district as strict filters for now. Category and beneficiary labels are too inconsistent and should only influence ranking. A scheme with unknown coverage stays in the results.

For complex queries, the agent can break the requirements into multiple search queries, retrieve candidates and combine the results.

**Finalized:** the embedding model is [`intfloat/multilingual-e5-small`](https://huggingface.co/intfloat/multilingual-e5-small), for both English and Marathi.

| Property | Value |
| --- | --- |
| Embedding size | 384 dimensions, which matches the existing database column |
| Input limit | 512 tokens; longer text is cut off |
| User questions | Must start with `query: ` |
| Scheme text | Must start with `passage: ` |

We will test it on real English and Marathi scheme questions before launch.

**Recommended:** embed one short text per scheme and language (name, authority, summary and search text). Merge vector and keyword results by rank. Do not add a vector index yet, because exact search is accurate and fast enough at this size. Details are in [Search and embeddings](Search-and-Embeddings.md).

### **Government scheme priority**

### **1**

**Zilla Parishad**

### **2**

**Mahamandal**

### **3**

**Maharashtra Government**

### **4**

**Government of India**

Relevance decides the order, and Python adds a small bonus for local schemes: `score = relevance × (1 + bonus)`. This is applied after the eligibility check and before the best five are chosen. It replaces strict ordering by level, which often moved the best match down the list.

| Level | Bonus |
| --- | --- |
| Zilla Parishad, only when the user's district is known | 5% |
| Mahamandal | 3.3% |
| Maharashtra Government | 1.7% |
| Government of India | 0% |

The values are in `LEVEL_BONUS` in `app/config.py`. A scheme limited to one district also gets no bonus while the user's district is unknown.

An irrelevant or ineligible district-level scheme will not take priority over a suitable central government scheme.

**Pending:** 67 schemes listed by Zilla Parishads are owned by the state or central government. We need to agree how these are ranked.

## **6. End-to-end workflow**

Personalized scheme recommendation workflow. The graph has three nodes: `agent`, `tools` and `check`. The agent chooses the steps below; `check` always runs before a reply is saved.

```mermaid
flowchart TD
    A[User message] --> B[Load profile and conversation]
    B --> C[Understand request and language]
    C --> D{Type of request?}
    D -- General question --> E[Search and get scheme details]
    D -- Recommendation --> F[Search for possible schemes]
    F --> G{Key information missing?}
    G -- Yes --> H[Ask user and save the answer]
    H --> F
    G -- No --> I[Check eligibility]
    I --> J[Remove duplicates and rank by priority]
    J --> K[Validate scheme IDs, evidence and links]
    E --> K
    K --> L[Answer in the user's language]
    L --> M[Save conversation]
```

| Saved state | Purpose |
| --- | --- |
| Messages | User messages and final replies. The last 12 are sent to the model |
| Profile | Facts the user has given |
| Schemes | ID, name and link of schemes found, so replies can be checked |
| Last search | Query and filters that "show more" continues, even after the question has left the recent messages |
| Steps, rounds, corrected | Working data for one message, cleared afterwards. At most 4 tool rounds |

**Asking for more schemes:** the schemes already shown are read from the `[#ID]` marks in earlier replies. The search query leaves them out, together with schemes of the same name from other bodies, so no second query or larger result is needed. This also happens when the user's own words clearly ask for others but the model forgets to say so. Changes such as another government level are applied on top of the last search. Only one search is remembered: after two different searches in one message, "more" continues the last one.

Tool results are not kept after a reply; scheme text is read again when needed. There is no conversation summary yet, because the saved profile and recent messages cover the current need without another model call.

If a reply names a scheme or link that no tool returned, the model gets one chance to correct it. After that, unknown links are removed and a reply with unknown schemes is replaced by a fixed message.

If Azure's content filter stops a message, the user is asked to rephrase it and the message is removed from the conversation. Otherwise it would be sent again with every later message and block those too.

In the English-first phase, a Marathi question searches the English data and the reply is in Marathi.

The agent retrieves potential schemes internally before asking follow-up questions. This helps it identify exactly what information is missing.

General scheme information queries can be answered directly without unnecessary eligibility questions.

## **7. Eligibility verification**

Initially, we will use **LLM-assisted eligibility analysis with evidence validation**, because eligibility information is not consistently structured across our existing scheme data.

The data confirms this decision: 1,237 of 1,527 schemes have eligibility rules, but only 58 are fully structured. Another 290 have none.

| Situation                              | Action                                   |
| -------------------------------------- | ---------------------------------------- |
| Eligibility conditions satisfied       | Recommend as preliminarily eligible      |
| User information missing               | Ask follow-up questions                  |
| Mandatory condition failed             | Exclude the scheme                       |
| Scheme eligibility information missing | Indicate manual verification is required |

We can gradually introduce a deterministic eligibility engine as our scheme data becomes more structured.

The chatbot must never invent eligibility conditions or guarantee government approval.

## **8. Chat history and memory**

We will use LangGraph's persistent checkpointing with PostgreSQL.

| Memory component     | Purpose                                         |
| -------------------- | ----------------------------------------------- |
| Chat history         | Store previous conversation messages            |
| LangGraph state      | Maintain current workflow and pending questions |
| User profile         | Remember previously provided user information   |
| Conversation summary | Reduce context size and token consumption       |
| Application progress | Track selected schemes and completed steps      |

### **Example stored user profile**

District

**Pune**

Applicant type

**Women's SHG**

Investment

**₹20 lakh**

Business activity

**Manufacturing**

Preferred language

**Marathi**

Previous subsidy

**Unknown**

When the user returns, the chatbot retrieves existing information and only asks relevant unanswered questions.

We will avoid sending the entire conversation history to the LLM on every request.

## **9. Hallucination prevention**

| Risk                             | Safeguard                                         |
| -------------------------------- | ------------------------------------------------- |
| Invented schemes                 | Validate scheme IDs against the database          |
| Incorrect eligibility            | Ground analysis in retrieved eligibility criteria |
| Premature recommendations        | Mandatory LangGraph validation stage              |
| Wrong government priority        | Python-controlled ranking                         |
| Details of the wrong scheme      | Details are read only for schemes found in the conversation |
| Unconfirmed application status   | Unknown status is sent as "not recorded"           |
| Repeated recommendations         | Schemes already shown are excluded in the search query |
| Fake application URLs            | Use stored official sources; exclude failed links |
| Unreviewed scheme data           | Show the official source and a verification note  |
| Repeated questions               | Persistent user profiles                          |
| Invalid tool arguments           | Pydantic validation                               |
| Excessive tool calls             | Execution limits                                  |
| Unauthorized database operations | Controlled SQLAlchemy services                    |

## **10. Finalized decisions**

| Component            | Selected approach                               |
| -------------------- | ----------------------------------------------- |
| Architecture         | Hybrid Agentic RAG                              |
| Orchestration        | LangGraph                                       |
| Initial agent count  | Single primary agent                            |
| Database             | PostgreSQL                                      |
| Data structure       | Unified multilingual scheme tables              |
| Languages            | English and Marathi; English data first         |
| Retrieval            | Hybrid search                                   |
| Government priority  | Relevance with a Python-controlled local bonus  |
| Eligibility          | Initially LLM-assisted with evidence validation |
| Memory               | LangGraph checkpoints + structured profiles     |
| Structured outputs   | Pydantic                                        |
| Embedding model      | multilingual-e5-small                           |
| Development strategy | Incremental and evaluation-driven               |

**Implemented, migration not yet run:** the column changes in section 3 and a separate loading path for Marathi.

**Recommended, awaiting approval:** no separate vector database, one embedding per scheme and language, and no vector index yet.

## **11. Pending decisions**

| Component      | What needs to be finalized                              |
| -------------- | ------------------------------------------------------- |
| Database       | Approved list of categories and other labels            |
| Data review    | Who reviews schemes and which may be shown              |
| Ranking        | Priority of state and central schemes listed by ZPs     |
| Marathi        | Source of the Marathi text                              |
| Search         | Tuning of result counts and ranking after testing       |
| Subagents      | Whether specialist agents are required                  |
| Memory         | How long to keep conversations and profiles             |
| Authentication | Guest and authenticated user support                    |
| Voice support  | Marathi speech-to-text and text-to-speech               |
| Deployment     | Hosting, security and infrastructure                    |

Recommendations for each are in [Decisions and risks](Decisions-and-Risks.md).

## **12. Development roadmap**

1. **Database preparation — Current phase**

   English extraction is complete. The migration fills districts and marks failed links. Remaining: agree the label lists and check weak rows.
2. **Database schema**

   Run the prepared migration on the real database.
3. **Search foundation**

   Generate English embeddings and search vectors, and establish hybrid retrieval.
4. **Python tools**

   Develop reusable retrieval, profile, eligibility and ranking tools.
5. **LangGraph agent**

   Establish agent execution, tool calling, conditional routing and follow-up questions.
6. **Persistent memory**

   Integrate conversation history, user profiles and checkpointing.
7. **Testing and optimization**

   Evaluate English and Marathi queries, accuracy, latency, tokens and tool-call behavior.
8. **Production readiness**

   Complete FastAPI integration, security, monitoring and deployment.

**Marathi track (parallel):** match rows, check pairs, load translations, generate embeddings and test. It can join at any point after step 3 and does not block the English launch.

## **Final architecture summary**

**Azure OpenAI**

Brain — understands, reasons and communicates.

**LangGraph**

Controller — manages agents, workflows and state.

**LangChain Core**

Connector — integrates models and tools.

**Python + Pydantic**

Business logic — retrieval, validation and ranking.

**PostgreSQL + pgvector**

Knowledge and memory — schemes, profiles and conversations.

**FastAPI**

Backend — connects the chatbot to the user interface.

**Our finalized architectural direction is LangGraph-based Hybrid Agentic RAG, starting with a single intelligent agent, reusable Python tools and a unified multilingual PostgreSQL database.**

Our immediate focus remains completing English database preparation before chatbot development. Marathi follows as additional rows. Exact implementation details and performance will be validated during the prototype stage.