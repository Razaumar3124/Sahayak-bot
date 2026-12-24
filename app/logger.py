"""Logging setup, per-request token counting and the API request log."""

import logging
import re
import sys
import time
import traceback
from contextvars import ContextVar
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from urllib.parse import quote

from starlette.responses import JSONResponse

FORMAT = '[%(asctime)s] - %(levelname)s - %(message)s'
APP_DIR = Path(__file__).parent
UUID_RE = re.compile(r'[0-9a-f]{8}(-?[0-9a-f]{4}){3}-?[0-9a-f]{12}', re.IGNORECASE)

logger = logging.getLogger('sahayak')


def setup_logging(level: str = 'INFO') -> None:
    """Send every log through one handler, so nothing is printed twice or in another format."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(FORMAT, datefmt='%Y-%m-%d %H:%M:%S'))
    # Libraries log request URLs and payload details at lower levels.
    logging.basicConfig(level=logging.WARNING, handlers=[handler], force=True)
    logger.setLevel(level)
    for name in ('uvicorn', 'uvicorn.error', 'uvicorn.access'):
        library = logging.getLogger(name)
        library.handlers.clear()
        library.propagate = True
    logging.getLogger('uvicorn.error').setLevel(logging.INFO)
    logging.getLogger('uvicorn.access').disabled = True  # Replaced by RequestLogMiddleware.


def log_exception(message: str, exc: BaseException) -> None:
    """Log where an error happened: our own code, then the line that raised it.

    The error's text is left out because it can hold user data or credentials.
    """
    frames = traceback.extract_tb(exc.__traceback__)
    ours = [frame for frame in frames[:-1] if Path(frame.filename).is_relative_to(APP_DIR)]
    trace = ' > '.join(f'{Path(frame.filename).name}:{frame.lineno} {frame.name}' for frame in [*ours, *frames[-1:]])
    logger.error('%s: %s at %s', message, type(exc).__name__, trace)


@dataclass
class TokenUsage:
    calls: int = 0
    input: int = 0
    cached: int = 0  # The part of `input` that Azure had already processed.
    output: int = 0
    total: int = 0


_usage: ContextVar[TokenUsage | None] = ContextVar('token_usage', default=None)


def record_llm_usage(metadata: dict | None) -> None:
    """Add one LLM call to the current request. `metadata` is LangChain's `usage_metadata`."""
    usage = _usage.get()
    if usage is None:
        return
    metadata = metadata or {}
    usage.calls += 1
    usage.input += metadata.get('input_tokens', 0)
    usage.cached += (metadata.get('input_token_details') or {}).get('cache_read') or 0
    usage.output += metadata.get('output_tokens', 0)
    usage.total += metadata.get('total_tokens', 0)


def _route(scope) -> str:
    """The route pattern, because a real session ID gives access to that conversation."""
    template = getattr(scope.get('route'), 'path', None)
    return template or UUID_RE.sub('{id}', quote(scope['path'], safe='/'))[:200]


class RequestLogMiddleware:
    """Logs one line per request and turns unexpected errors into a clean 500 response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        started = time.perf_counter()
        usage = TokenUsage()
        token = _usage.set(usage)
        status = None

        async def send_and_note(message):
            nonlocal status
            if message['type'] == 'http.response.start':
                status = message['status']
            await send(message)

        try:
            await self.app(scope, receive, send_and_note)
        except Exception as exc:
            log_exception('Unexpected error', exc)
            if status is None:
                body = {'error': {'code': 'internal_error', 'message': 'Something went wrong. Please try again.'}}
                await JSONResponse(body, 500)(scope, receive, send_and_note)
            status = 500
        finally:
            _usage.reset(token)
            self._log(scope, status or 499, usage, time.perf_counter() - started)

    @staticmethod
    def _log(scope, status: int, usage: TokenUsage, seconds: float) -> None:
        level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
        phrase = 'Client Closed Request' if status == 499 else HTTPStatus(status).phrase
        parts = [f'{scope["method"]} {_route(scope)}', f'{status} {phrase}']
        if usage.calls:
            parts.append(
                f'[calls={usage.calls}, in={usage.input}, cached={usage.cached}, out={usage.output}, tot={usage.total}]'
            )
        logger.log(level, ' - '.join([*parts, f'{seconds:.2f}s']))
