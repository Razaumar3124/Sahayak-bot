"""Errors with a safe message for the user. Raise these instead of HTTP errors outside `app/api`."""


class AppError(Exception):
    status = 500
    code = 'internal_error'
    message = 'Something went wrong. Please try again.'

    def __init__(self, message: str | None = None):
        self.message = message or self.message
        super().__init__(self.message)


class SessionNotFoundError(AppError):
    status = 404
    code = 'session_not_found'
    message = 'This session does not exist. Start a new one.'


class SessionBusyError(AppError):
    status = 409
    code = 'session_busy'
    message = 'The previous message is still being answered.'


class ContentBlockedError(AppError):
    status = 400
    code = 'content_blocked'
    message = 'This message was stopped by the content safety filter. Please rephrase it.'


class LLMUnavailableError(AppError):
    status = 503
    code = 'llm_unavailable'
    message = 'The assistant is temporarily unavailable. Please try again shortly.'


class DatabaseUnavailableError(AppError):
    status = 503
    code = 'database_unavailable'
    message = 'Scheme data is temporarily unavailable. Please try again shortly.'


class RequestTimeoutError(AppError):
    status = 504
    code = 'timeout'
    message = 'The answer took too long. Please try again.'


class StartupError(Exception):
    """The application cannot start. The message says what the operator must fix."""
