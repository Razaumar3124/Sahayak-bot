# Sahayak Bot

A chatbot that helps people in Maharashtra find government schemes, check eligibility and apply. English data first; Marathi follows as extra rows.

**Status:** the English chatbot API works end to end. It has been tested with a stand-in for Azure OpenAI, not yet with the real deployment. A Streamlit page is included for local testing.

## Setup

1. Install [uv](https://docs.astral.sh/uv/) and PostgreSQL with the pgvector extension.
2. Run `uv sync`.
3. Copy `.env.example` to `.env` and set the required values.
4. Create or update the tables by following the [migration guide](docs/Database-Migration.md).
5. Create the search embeddings: `uv run python -m app.embeddings.generate`. The first run downloads the model (0.47 GB).
6. Start the API: `uv run python -m app.main`, then open <http://127.0.0.1:8000/docs>.

On Windows always start it this way. Plain `uvicorn` picks an event loop that the PostgreSQL driver cannot use.

## Commands

| Task | Command |
| --- | --- |
| Check the database | `uv run python -m app.database.migrate check` |
| Migrate the database | `uv run python -m app.database.migrate upgrade` |
| Preview a data load | `uv run python -m app.ingestion.load RESULT.json --csv-dir FOLDER` |
| Create or refresh embeddings | `uv run python -m app.embeddings.generate` (add `--dry-run` to only count) |
| Start the API | `uv run python -m app.main` |
| Start the test page | `uv run streamlit run streamlit_app.py` |
| Run tests | `uv run pytest` |

## Tests

`uv run pytest` never contacts Azure. Database tests are skipped unless `TEST_DATABASE_URL` points to an **empty** throwaway database.

To test the real Azure deployment with the settings in `.env` (this uses a few thousand tokens):

```powershell
$env:RUN_LIVE_LLM_TESTS = "1"
uv run pytest tests/integration/test_azure_live.py -v
Remove-Item Env:RUN_LIVE_LLM_TESTS
```

These check tool calls, memory and replies in English, Marathi and Roman Marathi, using sample scheme data.

## Benchmark

`benchmarks/run.py` asks 30 fixed questions in English, Marathi and Roman Marathi and reports response time, tokens, LLM calls, database time and repeated schemes. It uses the real deployment and database in `.env`.

```powershell
uv run python benchmarks/run.py run after.json
uv run python benchmarks/run.py run before.json --code OLD_FOLDER
uv run python benchmarks/run.py compare before.json after.json
```

`OLD_FOLDER` is a copy of an earlier version, for example from `git worktree add OLD_FOLDER COMMIT`. The result files contain the replies, for judging quality by hand.

## Test page

A chat page for trying the bot on your own computer. It uses only the API below. Use two terminals in the project folder:

```text
uv run python -m app.main
uv run streamlit run streamlit_app.py
```

Wait for `Ready with LLM deployment ...` in the first terminal, then open <http://localhost:8501>.

- **Sample questions** in the sidebar cover search, eligibility, benefits, applying and memory.
- **Debug** in the sidebar shows backend health, session ID, saved facts, HTTP status, response time and the raw response. Token counts are in the backend log.
- The list of conversations is kept until Streamlit stops, because the API cannot list sessions. After that, old conversations stay in the database but no longer appear on the page.
- For another backend address, set `SAHAYAK_API_URL` in the terminal before starting the page: `$env:SAHAYAK_API_URL = "http://127.0.0.1:9000"`. It is not read from `.env`.

## API

| Request | Purpose |
| --- | --- |
| `POST /api/session` | Start a conversation; returns `session_id` |
| `POST /api/session/{session_id}` | Send `{"message": "..."}`; returns `reply` and `sources` |
| `GET /api/session/{session_id}` | Read the messages and saved facts |
| `DELETE /api/session/{session_id}` | Delete the conversation and saved facts |
| `GET /api/health` | Check the server and database |

A reply marks each scheme as `[#203]`. `sources` holds the name and official link for each mark, so the website should replace the marks with links. Errors look like `{"error": {"code": "...", "message": "..."}}`.

There is no sign-in yet: anyone who has a session ID can read that conversation.

## Structure

```text
sahayak-bot/
├── app/
│   ├── main.py                 Creates and starts the API
│   ├── config.py               Settings read from .env, and tuning values
│   ├── logger.py               Log format, request log, token counting
│   ├── api/                    Routes and request/response models
│   ├── workflows/
│   │   ├── chat.py             Sessions, messages, history, deletion
│   │   ├── graph.py            LangGraph state, nodes and routing
│   │   └── citations.py        Checks scheme IDs and links in replies
│   ├── agents/scheme_agent.py  Calls Azure OpenAI with the tools
│   ├── prompts/agent.py        System prompt, corrections, fallback replies
│   ├── tools/
│   │   ├── definitions.py      Tool names and arguments shown to the model
│   │   ├── toolset.py          Runs tool calls, ranks schemes
│   │   ├── eligibility.py      Compares rules with the user's facts
│   │   └── formatting.py       Shortens database rows for the model
│   ├── retrieval/              search.py (hybrid search), details.py (chosen sections)
│   ├── embeddings/             model.py (E5 model), generate.py (embedding command)
│   ├── exceptions/             errors.py, handlers.py (error responses)
│   ├── database/
│   │   ├── models.py           Tables, constraints and indexes
│   │   ├── connection.py       Engines, conversation pool, schema check
│   │   └── migrate.py          Check, backup, migrate, verify, roll back
│   ├── ingestion/
│   │   ├── reader.py           Reads source CSV rows
│   │   ├── validation.py       Checks records against their source
│   │   ├── store.py            Saves English and Marathi records
│   │   └── load.py             Load command with preview and confirmation
│   ├── schemas/
│   │   ├── scheme.py           Pydantic models for scheme data
│   │   ├── profile_fields.py   Field names allowed in eligibility rules
│   │   └── profile.py          Facts a user can share, and their checks
│   └── utils/
│       ├── districts.py        District names and their older names
│       ├── labels.py           Merges singular and plural labels
│       └── links.py            Extracts links and marks failed ones
├── streamlit_app.py            Test page: conversations and page layout
├── ui/
│   ├── client.py               HTTP client for the API
│   ├── components.py           Messages, sample questions, debug panel
│   └── config.py               Backend address, timeouts, sample questions
├── .streamlit/config.toml      Streamlit settings (local access only)
├── migrations/                 Alembic revisions and backfill data
├── benchmarks/run.py           Asks fixed questions and measures the answers
├── tests/
│   ├── helpers.py              Sample rows, schemes, rules and a stand-in model
│   ├── unit/                   Run anywhere
│   └── integration/            Need a throwaway database
├── docs/                       Architecture and technical documents
├── CSVs/                       Database exports used for analysis
├── alembic.ini
├── pyproject.toml, uv.lock     Dependencies
└── .env.example                Environment template
```

**Dependency rule:** `api` → `workflows` → `agents` and `tools` → `retrieval` → `embeddings` and `database`. Lower layers never import from higher ones. `schemas`, `utils`, `prompts`, `exceptions`, `config.py` and `logger.py` can be used anywhere.

**Marathi** needs no new folders: language is a value on each row, not a separate module.

## Documentation

Start with the [architecture](docs/Architecture.md), which links to the other documents.
