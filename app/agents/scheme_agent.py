"""Calls Azure OpenAI for the primary agent. The only module that knows the LLM provider."""

from typing import Any

import openai
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, SystemMessage
from langchain_openai import AzureChatOpenAI

from app.config import LLM_TEMPERATURE, Settings
from app.exceptions.errors import ContentBlockedError, LLMUnavailableError, RequestTimeoutError
from app.logger import log_exception, record_llm_usage
from app.prompts.agent import LANGUAGE_REMINDERS, system_prompt
from app.tools.definitions import TOOLS


def create_model(config: Settings) -> AzureChatOpenAI:
    return AzureChatOpenAI(
        azure_endpoint=str(config.azure_openai_endpoint),
        api_key=config.azure_openai_api_key,
        azure_deployment=config.azure_openai_deployment_name,
        api_version=config.azure_openai_api_version,
        temperature=LLM_TEMPERATURE,
        timeout=config.llm_timeout_seconds,
        max_retries=config.max_retries - 1,  # The SDK does not count the first attempt.
    )


def _repair_tool_calls(message: AIMessage) -> AIMessage:
    """Turn calls with broken JSON into calls without arguments.

    The toolset then explains the mistake to the model. Every call needs an answer, or Azure rejects the next request.
    """
    if not message.invalid_tool_calls:
        return message
    broken = [
        {'name': call['name'] or 'unknown', 'args': {}, 'id': call['id'], 'type': 'tool_call'}
        for call in message.invalid_tool_calls
    ]
    return message.model_copy(update={'tool_calls': [*message.tool_calls, *broken], 'invalid_tool_calls': []})


class SchemeAgent:
    def __init__(self, model: BaseChatModel):
        tools = list(TOOLS.values())
        self._with_tools = model.bind_tools(tools)
        # The tools stay in the request because earlier steps refer to them, but may not be called.
        self._answer_only = model.bind_tools(tools, tool_choice='none')

    async def reply(
        self, messages: list[AnyMessage], profile: dict[str, Any], allow_tools: bool, language: str
    ) -> AIMessage:
        model = self._with_tools if allow_tools else self._answer_only
        reminder = [SystemMessage(LANGUAGE_REMINDERS[language])] if language in LANGUAGE_REMINDERS else []
        try:
            message = await model.ainvoke([SystemMessage(system_prompt(profile)), *messages, *reminder])
        except openai.APITimeoutError as exc:
            log_exception('LLM timed out', exc)
            raise RequestTimeoutError from exc
        except openai.OpenAIError as exc:
            if getattr(exc, 'code', None) == 'content_filter':
                raise ContentBlockedError from exc
            status = getattr(exc, 'status_code', None)
            log_exception(f'LLM call failed (HTTP {status})' if status else 'LLM call failed', exc)
            raise LLMUnavailableError from exc
        except ValueError as exc:
            # LangChain's only signal that Azure's filter stopped the reply, as opposed to the question.
            if 'content filter' in str(exc):
                raise ContentBlockedError from exc
            raise
        record_llm_usage(message.usage_metadata)
        return _repair_tool_calls(message)
