"""Creates the API and starts it: `uv run python -m app.main`."""

import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import psycopg
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg_pool import PoolTimeout
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.agents.scheme_agent import SchemeAgent, create_model
from app.api.routes import router
from app.config import Settings, settings
from app.database.connection import check_schema, create_api_engine, create_conversation_pool
from app.database.models import translations
from app.embeddings.model import Embedder
from app.exceptions.errors import StartupError
from app.exceptions.handlers import register_handlers
from app.logger import RequestLogMiddleware, logger, setup_logging
from app.tools.toolset import Toolset
from app.workflows.chat import ChatService
from app.workflows.graph import build_graph

# Psycopg cannot use the event loop that Windows picks by default.
EVENT_LOOP = 'asyncio:SelectorEventLoop' if sys.platform == 'win32' else 'auto'


def load_settings() -> Settings:
    try:
        return settings()
    except ValidationError as exc:
        problems = '; '.join(f'{".".join(map(str, e["loc"])).upper()}: {e["msg"]}' for e in exc.errors())
        raise StartupError(f'Invalid configuration. {problems}. See .env.example') from None


async def _check_data(engine) -> None:
    async with engine.connect() as conn:
        await conn.run_sync(check_schema)
        missing = await conn.scalar(select(func.count()).where(
            translations.c.language_code == 'en', translations.c.embedding.is_(None)
        ))
    if missing:
        logger.warning('%d schemes have no embedding; run: python -m app.embeddings.generate', missing)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create the shared resources once: database pools, embedding model, LLM client and graph."""
    if sys.platform == 'win32' and isinstance(asyncio.get_running_loop(), asyncio.ProactorEventLoop):
        raise StartupError(f'On Windows start with "python -m app.main", or pass --loop {EVENT_LOOP} to uvicorn')
    config: Settings = app.state.config
    engine = create_api_engine(config)
    pool = create_conversation_pool(config)
    try:
        try:
            await _check_data(engine)
            await pool.open(wait=True, timeout=pool.timeout)
            # Only messages and plain values are saved, so no other types may be loaded back.
            checkpointer = AsyncPostgresSaver(pool, serde=JsonPlusSerializer(allowed_msgpack_modules=None))
            await checkpointer.setup()
        except (SQLAlchemyError, psycopg.Error, PoolTimeout) as exc:
            raise StartupError(f'Cannot use the database ({type(exc).__name__}). Check DATABASE_URL') from None
        except RuntimeError as exc:
            raise StartupError(str(exc)) from None
        embedder = await asyncio.to_thread(Embedder)
        await embedder.embed_query('warm up')
        graph = build_graph(SchemeAgent(create_model(config)), Toolset(engine, embedder), checkpointer)
        app.state.engine = engine
        app.state.chat = ChatService(graph, config.request_timeout_seconds)
        logger.info('Ready with LLM deployment %s', config.azure_openai_deployment_name)
        yield
    finally:
        await pool.close()
        await engine.dispose()


def create_app(config: Settings | None = None, lifespan=lifespan) -> FastAPI:
    config = config or load_settings()
    setup_logging(config.log_level)
    app = FastAPI(title='Sahayak Bot', lifespan=lifespan)
    app.state.config = config
    register_handlers(app)
    app.add_middleware(RequestLogMiddleware)
    if config.allowed_origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=config.allowed_origins, allow_methods=['GET', 'POST', 'DELETE'],
            allow_headers=['Content-Type'],
        )
    app.include_router(router)
    return app


def main() -> int:
    try:
        app = create_app()
    except StartupError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1
    config: Settings = app.state.config
    uvicorn.run(app, host=config.api_host, port=config.api_port, loop=EVENT_LOOP, log_config=None, access_log=False)
    return 0


if __name__ == '__main__':
    sys.exit(main())
