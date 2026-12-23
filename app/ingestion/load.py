"""Preview an extraction result file and, only after explicit confirmation, insert it into PostgreSQL."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select

from app.database.connection import check_schema, engine
from app.database.models import sources
from app.ingestion.reader import read_rows
from app.ingestion.store import save
from app.ingestion.validation import validate_batch
from app.schemas.scheme import Batch, Scheme


def load_records(json_path: Path, csv_dir: Path = Path('.'), pairs: dict[str, str] | None = None):
    """Revalidate every record against its source CSV. Returns (valid records, problems)."""
    pairs = pairs or {}
    data = json.loads(json_path.read_text(encoding='utf-8'))
    source = csv_dir / Path(data['source_file']).name
    rows = {row.key: row for row in read_rows(source, data.get('language'), data.get('identity_map'))}
    shared_ids = Counter(row.common_scheme_id for row in rows.values() if row.common_scheme_id)
    records, problems, seen = [], [], set()
    for record in data['records']:
        key = record['row_key']
        row = rows.get(key)
        try:
            if key in seen:
                raise ValueError('duplicate record')
            seen.add(key)
            if row is None or row.fingerprint != record['fingerprint']:
                raise ValueError('source row is missing or has changed; extract it again')
            if row.language != 'en' and shared_ids[row.common_scheme_id] > 1 and key not in pairs:
                raise ValueError('several rows share this common scheme ID; choose one in the mapping file')
            # `urls` was added next to the schema fields; links are rebuilt from the source row instead.
            scheme = Scheme.model_validate({k: v for k, v in record['scheme'].items() if k != 'urls'})
            validate_batch(Batch(records=[scheme]), [row])
        except (ValueError, ValidationError) as exc:
            problems.append((key, str(exc).splitlines()[0]))
            continue
        records.append((row, scheme))
    return records, problems


def preview(records) -> str:
    return '\n'.join(
        f'- {row.key} [{row.language}] {scheme.translation.scheme_name}\n'
        f'    level={scheme.government_level} categories={", ".join(scheme.categories) or "-"}\n'
        f'    benefits={len(scheme.benefit_details or [])} documents={len(scheme.required_documents or [])}'
        f' warnings={len(scheme.warnings)}'
        for row, scheme in records
    )


def existing_keys(keys: list[str]) -> set[str]:
    with engine().connect() as conn:
        check_schema(conn)
        return set(conn.execute(select(sources.c.source_key).where(sources.c.source_key.in_(keys))).scalars())


def insert(records, confirm, pairs: dict[str, str] | None = None) -> tuple[int, int, int]:
    """Insert rows not yet in the database, if `confirm(phrase)` returns the phrase.

    Rows already present are skipped, so re-importing never overwrites anything.
    Returns (inserted, skipped, failed).
    """
    pairs = pairs or {}
    present = existing_keys([row.key for row, _ in records])
    new = [(row, scheme) for row, scheme in records if row.key not in present]
    print(f'{len(new)} new record(s); {len(present)} already in the database and left untouched.')
    if not new:
        return 0, len(present), 0
    print(preview(new))
    phrase = f'INSERT {len(new)}'
    if confirm(phrase) != phrase:
        print('Not confirmed. Nothing was written.')
        return 0, len(present), 0
    inserted = failed = 0
    for row, scheme in new:
        try:
            save(row, scheme, pairs.get(row.key))
            inserted += 1
        except ValueError as exc:
            failed += 1
            print(f'Failed {row.key}: {exc}')
        except Exception as exc:
            failed += 1
            print(f'Failed {row.key} ({type(exc).__name__})')
    return inserted, len(present), failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Review a result file; insert only with --insert and confirmation')
    parser.add_argument('json_file', type=Path)
    parser.add_argument('--csv-dir', type=Path, default=Path('.'), help='folder holding the source CSV')
    parser.add_argument('--pairs', type=Path, help='JSON object of reviewed {Marathi source_key: English source_key}')
    parser.add_argument('--exclude', nargs='+', default=[], metavar='ROW_KEY', help='row keys to leave out')
    parser.add_argument('--insert', action='store_true', help='connect to PostgreSQL and ask for confirmation')
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding='utf-8')

    pairs = json.loads(args.pairs.read_text(encoding='utf-8')) if args.pairs else {}
    records, problems = load_records(args.json_file, args.csv_dir, pairs)
    excluded = set(args.exclude)
    unknown = excluded - {row.key for row, _ in records} - {key for key, _ in problems}
    if unknown:
        print(f'Unknown row key(s) to exclude: {sorted(unknown)}')
        return 2
    records = [(row, scheme) for row, scheme in records if row.key not in excluded]
    problems = [(key, reason) for key, reason in problems if key not in excluded]
    print(f'{len(records)} valid record(s), {len(problems)} rejected, {len(excluded)} excluded.')
    for key, reason in problems:
        print(f'  rejected {key}: {reason}')
    if not args.insert:
        print(preview(records))
        print('Preview only; PostgreSQL was not contacted. Add --insert to load.')
        return 1 if problems else 0
    if problems:
        print('Fix, map or exclude the rejected records before inserting.')
        return 1
    if not sys.stdin.isatty():
        print('Insertion needs a person at an interactive terminal.')
        return 2
    try:
        inserted, skipped, failed = insert(
            records, lambda phrase: input(f'Type "{phrase}" to write to PostgreSQL: ').strip(), pairs
        )
    except Exception as exc:
        # The message may contain connection details, so print the type only.
        print(f'Database unavailable or not migrated ({type(exc).__name__}). Check settings and the migration.')
        return 2
    print(f'Inserted {inserted}, skipped {skipped}, failed {failed}.')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
