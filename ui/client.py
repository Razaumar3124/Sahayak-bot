"""HTTP client for the Sahayak API. Every call returns an ApiResult; failures never raise."""

import time
from dataclasses import dataclass
from typing import Any

import httpx2

from ui.config import API_URL, CHAT_TIMEOUT, CONNECT_TIMEOUT, QUICK_TIMEOUT


@dataclass(frozen=True)
class ApiResult:
    action: str
    seconds: float
    status: int | None = None  # None when no response arrived.
    body: Any = None
    error: str | None = None  # A message for the user, or None on success.

    @property
    def session_missing(self) -> bool:
        return self.status == 404


class ApiClient:
    def __init__(self, base_url: str = API_URL, transport: httpx2.BaseTransport | None = None):
        self.base_url = base_url
        self._http = httpx2.Client(base_url=base_url, transport=transport)

    def health(self) -> ApiResult:
        return self._call('Health check', 'GET', '/api/health')

    def create_session(self) -> ApiResult:
        return self._call('Create conversation', 'POST', '/api/session')

    def send_message(self, session_id: str, message: str) -> ApiResult:
        return self._call('Send message', 'POST', f'/api/session/{session_id}', CHAT_TIMEOUT, {'message': message})

    def history(self, session_id: str) -> ApiResult:
        return self._call('Load conversation', 'GET', f'/api/session/{session_id}')

    def delete_session(self, session_id: str) -> ApiResult:
        return self._call('Delete conversation', 'DELETE', f'/api/session/{session_id}')

    def _call(self, action: str, method: str, path: str, timeout: float = QUICK_TIMEOUT, json: Any = None) -> ApiResult:
        started = time.perf_counter()
        status = body = error = None
        try:
            response = self._http.request(
                method, path, json=json, timeout=httpx2.Timeout(timeout, connect=CONNECT_TIMEOUT)
            )
            status = response.status_code
            body = response.json() if response.content else None
            if not response.is_success:
                error = body['error']['message']
        except (httpx2.ConnectError, httpx2.ConnectTimeout):
            error = f'Cannot reach the backend at {self.base_url}. Start it with: uv run python -m app.main'
        except httpx2.TimeoutException:
            error = 'The backend did not answer in time. Please try again.'
        except httpx2.HTTPError:
            error = 'The connection to the backend was lost. Please try again.'
        except (ValueError, KeyError, TypeError):
            error = f'The backend sent an unexpected response (HTTP {status}). Check SAHAYAK_API_URL.'
        return ApiResult(action, time.perf_counter() - started, status, body, error)
