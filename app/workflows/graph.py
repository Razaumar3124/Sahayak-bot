"""Conversation graph: agent <-> tools, then a mandatory check of the reply before it is saved."""

import re
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from app.agents.scheme_agent import SchemeAgent
from app.config import HISTORY_MESSAGES, MAX_REMEMBERED_SCHEMES, MAX_TOOL_ROUNDS
from app.prompts.agent import EMPTY_REPLY_CORRECTION, FALLBACK_REPLY, MARATHI_CORRECTION, citation_correction
from app.tools.toolset import Context, Toolset
from app.workflows import citations

# Common words that neither English nor Hindi uses. Two of them mark a message as Marathi.
_ROMAN_MARATHI_RE = re.compile(
    r'\b(?:mala|mazya|majhya|mazi|majhi|maza|majha|aahe|aahet|ahe|ahet|pahije|sathi|saathi|madhe|madhye|kiti|konti|'
    r'konta|kontya|kay|nahi|ajun|aankhi|milte|milel|milnar|tyasathi|karaycha|havi|hava|mulila|mulala|aamhi|tumhi)\b'
)
# Requests for other schemes. Must not match "tell me more about ...", which concerns a scheme already shown.
_MORE_RE = re.compile(
    r'\b(?:any|some|show(?: me)?) (?:more|others?)\b(?! (?:about|details?|info\w*|documents?))'
    r'|\b(?:other|more|another|additional|different) (?:\w+ ){0,2}(?:schemes?|scholarships?|loans?|options?|yojanas?)\b'
    r'|\b(?:ajun|aankhi|anakhi|itar|dusrya) (?:\w+ )?yojana'
    r'|(?:आणखी|अजून|इतर|दुसऱ्या)\s+(?:\S+\s+)?योजना',
    re.IGNORECASE,
)


class State(TypedDict, total=False):
    # Kept for the whole conversation.
    messages: Annotated[list[AnyMessage], add_messages]  # User messages and final replies only.
    profile: dict[str, Any]
    schemes: dict[str, dict[str, Any]]  # ID -> name and URL of schemes the tools returned.
    last_search: dict[str, Any] | None  # What "show more" continues, even after the question left the history.
    # Reset for every user message.
    steps: list[AnyMessage]  # Tool calls and results, which are large and only useful once.
    rounds: int
    corrected: bool


def new_turn(message: HumanMessage) -> State:
    return {'messages': [message], 'steps': [], 'rounds': 0, 'corrected': False}


def message_language(message: str) -> str:
    """Which stored text to show. Marathi typed in English letters gets English text; the model still replies in kind."""
    return 'mr' if re.search(r'[\u0900-\u097F]', message) else 'en'


def reply_language(message: str) -> str:
    """Like `message_language`, but `mr-Latn` for Marathi typed in English letters."""
    if message_language(message) == 'en' and len(set(_ROMAN_MARATHI_RE.findall(message.lower()))) >= 2:
        return 'mr-Latn'
    return message_language(message)


def in_marathi_script(reply: str) -> bool:
    """Whether Devanagari is a fair share of the reply. Scheme names and links may stay in English."""
    text = re.sub(r'https?://\S+', '', reply)
    marathi, english = len(re.findall(r'[\u0900-\u097F]', text)), len(re.findall(r'[A-Za-z]', text))
    return marathi * 4 >= english


def recent_history(messages: list[AnyMessage]) -> list[AnyMessage]:
    recent = messages[-HISTORY_MESSAGES:]
    while recent and not isinstance(recent[0], HumanMessage):
        recent = recent[1:]
    return recent


def tool_context(state: State) -> Context:
    question = state['messages'][-1].text
    replies = '\n'.join(message.text for message in state['messages'] if isinstance(message, AIMessage))
    shown = frozenset(map(int, citations.cited_ids(replies)))
    typed = map(int, re.findall(r'#(\d{1,9})\b', question))  # The user may name a scheme by its ID.
    return Context(
        shown=shown, known=shown.union(map(int, state.get('schemes', {})), typed), last_search=state.get('last_search'),
        wants_more=bool(_MORE_RE.search(question)),
    )


def build_graph(agent: SchemeAgent, toolset: Toolset, checkpointer: BaseCheckpointSaver):
    async def call_agent(state: State) -> State:
        reply = await agent.reply(
            [*recent_history(state['messages']), *state['steps']],
            state.get('profile', {}),
            allow_tools=state['rounds'] < MAX_TOOL_ROUNDS,
            language=reply_language(state['messages'][-1].text),
        )
        return {'steps': [*state['steps'], reply]}

    async def call_tools(state: State) -> State:
        results = await toolset.run(
            state['steps'][-1].tool_calls, state.get('profile', {}), message_language(state['messages'][-1].text),
            tool_context(state),
        )
        # Newest last, so the oldest ones are forgotten first.
        schemes = {key: value for key, value in state.get('schemes', {}).items() if key not in results.schemes}
        remembered = list({**schemes, **results.schemes}.items())[-MAX_REMEMBERED_SCHEMES:]
        return {
            'steps': [*state['steps'], *results.messages],
            'profile': results.profile,
            'schemes': dict(remembered),
            'last_search': results.last_search,
            'rounds': state['rounds'] + 1,
        }

    async def check_reply(state: State) -> State:
        reply = state['steps'][-1]
        text = citations.normalize_ids(reply.text.strip())
        known = state.get('schemes', {})
        # Links come from the tools now, or from messages that were checked in earlier turns.
        trusted = [scheme['url'] or '' for scheme in known.values()]
        trusted += [message.text for message in state['messages']]
        trusted += [message.text for message in state['steps'] if isinstance(message, ToolMessage)]
        allowed_urls = {url for source in trusted for url in citations.find_urls(source)}
        wrong_ids = [scheme_id for scheme_id in citations.cited_ids(text) if scheme_id not in known]
        wrong_urls = [url for url in citations.find_urls(text) if url not in allowed_urls]
        language = message_language(state['messages'][-1].text)
        # Asked for once only: the user may have wanted another language, and the content itself is sound.
        wrong_language = language == 'mr' and not state['corrected'] and not in_marathi_script(text)
        if text and not wrong_ids and not wrong_urls and not wrong_language:
            return {'messages': [AIMessage(text)], 'steps': []}
        if not state['corrected']:
            problems = [] if text else [EMPTY_REPLY_CORRECTION]
            if wrong_ids or wrong_urls:
                problems.append(citation_correction(wrong_ids, wrong_urls))
            if text and wrong_language:
                problems.append(MARATHI_CORRECTION)
            # A tool call that will not run must not stay, because the LLM API expects a result for each one.
            steps = state['steps'][:-1] if reply.tool_calls else state['steps']
            return {'steps': [*steps, HumanMessage(' '.join(problems))], 'corrected': True}
        # A reply that names unknown schemes cannot be repaired by hiding the ID.
        if not text or wrong_ids:
            text = FALLBACK_REPLY[language]
        else:
            text = citations.remove_urls(text, wrong_urls)
        return {'messages': [AIMessage(text)], 'steps': []}

    def after_agent(state: State) -> str:
        return 'tools' if state['steps'][-1].tool_calls and state['rounds'] < MAX_TOOL_ROUNDS else 'check'

    graph = StateGraph(State)
    graph.add_node('agent', call_agent)
    graph.add_node('tools', call_tools)
    graph.add_node('check', check_reply)
    graph.add_edge(START, 'agent')
    graph.add_conditional_edges('agent', after_agent, ['tools', 'check'])
    graph.add_edge('tools', 'agent')
    graph.add_conditional_edges('check', lambda state: 'agent' if state['steps'] else END, ['agent', END])
    return graph.compile(checkpointer=checkpointer)
