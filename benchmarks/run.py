"""Asks 30 fixed questions through the real graph and measures each answer. Uses the real Azure deployment.

Run from the project folder, so that .env is found:

    python benchmarks/run.py run after.json                      # the current code
    python benchmarks/run.py run before.json --code OLD_FOLDER   # another copy of the code, with the same settings
    python benchmarks/run.py compare before.json after.json

Conversations are kept in memory only. The result files hold the replies, for judging relevance and quality by hand.
"""

import argparse
import asyncio
import json
import re
import statistics
import sys
import time
from pathlib import Path

# Each list is one conversation. MORE marks questions whose answer must not repeat an earlier scheme.
MORE = '+ '
# Words that show a question or reply to be Marathi in English letters.
ROMAN_MARATHI = re.compile(r'\b(?:aahet?|ahet?|sathi|madhe|kiti|milte|pahije|tumhi|tumchya|kinva|aani)\b', re.IGNORECASE)
CONVERSATIONS = [
    ['I am a 30 year old woman in Pune and want to start a small business. Which schemes can help me?',
     MORE + 'Are there any other schemes?', MORE + 'Show me more, but only central government ones.',
     'What documents do I need for the first one?'],
    ['मी साताऱ्यातील शेतकरी आहे. ठिबक सिंचनासाठी कोणती योजना आहे?', MORE + 'आणखी योजना आहेत का?',
     'पहिल्या योजनेसाठी अर्ज कसा करायचा?'],
    ['Mazya mulila college sathi scholarship pahije, kontya yojana aahet?', MORE + 'Ajun yojana aahet ka?'],
    ['I am a farmer in Latur. Which schemes help me buy farm equipment?',
     MORE + 'I am 45 years old and belong to a Scheduled Caste. Any others?'],
    ['मी पालघरमधील आदिवासी महिला आहे. माझ्यासाठी कोणत्या योजना आहेत?', MORE + 'अजून योजना दाखवा'],
    ['I need a loan for my dairy business in Nashik.', 'Which scholarships are there for OBC students after 12th?',
     MORE + 'Show me more schemes.'],
    ['Which pension or support schemes are there for widows in Beed?', MORE + 'Any more?', MORE + 'Any more?'],
    ['Who is eligible for the PMEGP scheme?'],
    ['PMEGP madhe kiti subsidy milte?'],
    ['विधवा पेन्शन योजनेसाठी पात्रता काय आहे?'],
    ['My son is 60 percent disabled and we live in Nagpur. What financial help is available?'],
    ['Which capital subsidies can a new manufacturing MSME in Pune get?'],
    ['महिला बचत गटासाठी कोणत्या कर्ज योजना आहेत?'],
    ['Is the PMEGP application open right now?'],
    ['Mi Solapur chi mahila aahe, shilai machine sathi yojana aahe ka?'],
    ['Write a poem about cricket.'],
    ['Which schemes are for me?'],
    ['मी लातूरमधील अनुसूचित जातीचा उद्योजक आहे. व्यवसायासाठी कोणत्या योजना आहेत?'],
]


class Meter:
    """Counts the LLM and database work of one question, without help from the code being measured."""

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.values = {'llm_calls': 0, 'input': 0, 'cached': 0, 'output': 0, 'llm_s': 0.0, 'db_queries': 0, 'db_ms': 0.0, 'tools': []}

    def llm(self, metadata: dict | None) -> None:
        metadata = metadata or {}
        self.values['llm_calls'] += 1
        self.values['input'] += metadata.get('input_tokens', 0)
        self.values['cached'] += (metadata.get('input_token_details') or {}).get('cache_read') or 0
        self.values['output'] += metadata.get('output_tokens', 0)

    def watch_agent(self, agent) -> None:
        reply = agent.reply

        async def timed(*args, **kwargs):
            started = time.perf_counter()
            try:
                return await reply(*args, **kwargs)
            finally:
                self.values['llm_s'] += time.perf_counter() - started

        agent.reply = timed

    def watch_tools(self, toolset) -> None:
        run = toolset.run

        async def recorded(calls, *args):
            self.values['tools'] += [[call['name'], call['args']] for call in calls]
            return await run(calls, *args)

        toolset.run = recorded

    def watch_database(self, engine) -> None:
        from sqlalchemy import event

        @event.listens_for(engine.sync_engine, 'before_cursor_execute')
        def start(conn, cursor, statement, parameters, context, many):
            context.started = time.perf_counter()

        @event.listens_for(engine.sync_engine, 'after_cursor_execute')
        def stop(conn, cursor, statement, parameters, context, many):
            self.values['db_queries'] += 1
            self.values['db_ms'] += (time.perf_counter() - context.started) * 1000


async def ask_all() -> list[dict]:
    from langgraph.checkpoint.memory import InMemorySaver

    from app.agents import scheme_agent
    from app.config import settings
    from app.database.connection import create_api_engine
    from app.embeddings.model import Embedder
    from app.tools.toolset import Toolset
    from app.workflows.chat import ChatService
    from app.workflows.graph import build_graph

    meter, config = Meter(), settings()
    scheme_agent.record_llm_usage = meter.llm
    engine, embedder = create_api_engine(config), Embedder()
    meter.watch_database(engine)
    agent = scheme_agent.SchemeAgent(scheme_agent.create_model(config))
    meter.watch_agent(agent)
    toolset = Toolset(engine, embedder)
    meter.watch_tools(toolset)
    chat = ChatService(build_graph(agent, toolset, InMemorySaver()), config.request_timeout_seconds)
    await chat.send(await chat.create(), 'Which schemes help farmers?')  # Opens connections; not measured.
    results = []
    for conversation in CONVERSATIONS:
        session_id, shown = await chat.create(), set()
        for line in conversation:
            question = line.removeprefix(MORE)
            meter.reset()
            started = time.perf_counter()
            try:
                answer, error = await chat.send(session_id, question), None
            except Exception as exc:
                answer, error = {'reply': '', 'sources': []}, type(exc).__name__
            cited = {source['scheme_id']: source['name'] for source in answer['sources']}
            names = {name.lower() for name in cited.values()}
            results.append({
                'question': question, 'more': line.startswith(MORE), 'seconds': time.perf_counter() - started,
                **meter.values, 'schemes': cited, 'repeated': sorted(names & shown), 'error': error,
                'script_ok': bool(re.search(r'[\u0900-\u097F]', answer['reply'])) == bool(re.search(r'[\u0900-\u097F]', question)),
                'roman_ok': bool(ROMAN_MARATHI.search(answer['reply'])) if ROMAN_MARATHI.search(question) else None,
                'reply': answer['reply'],
            })
            shown |= names
            print(f'{len(results):2} {results[-1]["seconds"]:6.2f}s {len(cited)} schemes  {question[:60]}', flush=True)
    await engine.dispose()
    return results


def summary(results: list[dict]) -> dict[str, float]:
    good = [result for result in results if not result['error']]
    seconds, more = [result['seconds'] for result in good], [result for result in good if result['more']]
    totals = {name: sum(result[name] for result in good) for name in ('llm_calls', 'input', 'cached', 'output', 'db_queries')}
    return {
        'answered': len(good),
        'median seconds': statistics.median(seconds),
        'P90 seconds': statistics.quantiles(seconds, n=10, method='inclusive')[-1],
        'median LLM seconds': statistics.median(result['llm_s'] for result in good),
        'median database ms': statistics.median(result['db_ms'] for result in good if result['db_queries']),
        **{f'total {name}': value for name, value in totals.items()},
        'show-more answers with repeats': sum(bool(result['repeated']) for result in more),
        'show-more answers without schemes': sum(not result['schemes'] for result in more),
        'replies in the wrong script': sum(not result['script_ok'] for result in good),
        'Roman Marathi answered in English': sum(result.get('roman_ok') is False for result in good),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    run = commands.add_parser('run')
    run.add_argument('result', type=Path)
    run.add_argument('--code', type=Path, default=Path(__file__).resolve().parents[1])
    compare = commands.add_parser('compare')
    compare.add_argument('files', type=Path, nargs=2)
    args = parser.parse_args()
    if args.command == 'run':
        sys.path.insert(0, str(args.code.resolve()))
        loop = asyncio.SelectorEventLoop if sys.platform == 'win32' else None  # Psycopg cannot use the Windows default.
        results = asyncio.run(ask_all(), loop_factory=loop)
        args.result.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
        for name, value in summary(results).items():
            print(f'{name:36}{value:12.2f}')
    else:
        before, after = (summary(json.loads(path.read_text(encoding='utf-8'))) for path in args.files)
        print(f'{"":36}{"before":>12}{"after":>12}')
        for name in before:
            print(f'{name:36}{before[name]:12.2f}{after[name]:12.2f}')


if __name__ == '__main__':
    main()
