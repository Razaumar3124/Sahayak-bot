"""Create embeddings for scheme texts that are new, changed or made by another model. Safe to rerun."""

import argparse
import hashlib
import sys

from pydantic import ValidationError
from sqlalchemy import bindparam, select, update
from sqlalchemy.exc import SQLAlchemyError

from app.config import EMBEDDING_MODEL
from app.database.connection import check_schema, engine
from app.database.models import translations as t
from app.embeddings.model import PASSAGE_PREFIX, Embedder

BATCH_SIZE = 64
TEXT_COLUMNS = ('scheme_name', 'authority_name', 'summary', 'search_text')


def embedding_text(row) -> str:
    return '. '.join(value.strip().rstrip('.') for name in TEXT_COLUMNS if (value := getattr(row, name)))


def text_hash(text: str) -> str:
    return hashlib.sha256((PASSAGE_PREFIX + text).encode()).hexdigest()


def outdated_rows(conn) -> list[tuple[int, str, str]]:
    """(row ID, text, hash) of every row whose embedding is missing or no longer matches."""
    columns = [t.c[name] for name in TEXT_COLUMNS]
    query = select(
        t.c.id, *columns, t.c.embedding_model, t.c.embedding_input_hash, t.c.embedding.is_(None).label('missing')
    ).order_by(t.c.id)
    found = []
    for row in conn.execute(query):
        text = embedding_text(row)
        digest = text_hash(text)
        if text and (row.missing or row.embedding_model != EMBEDDING_MODEL or row.embedding_input_hash != digest):
            found.append((row.id, text, digest))
    return found


def generate(database, embedder: Embedder, report=print) -> int:
    """Each batch is saved separately, so an interrupted run continues where it stopped."""
    with database.connect() as conn:
        check_schema(conn)
        rows = outdated_rows(conn)
    cut_off = [row_id for row_id, text, _ in rows if embedder.too_long(text)]
    if cut_off:
        report(f'WARNING: {len(cut_off)} text(s) exceed the model limit and will be cut off. Row IDs: {cut_off[:20]}')
    # Similar lengths together waste less padding.
    rows.sort(key=lambda row: len(row[1]))
    statement = (
        update(t)
        .where(t.c.id == bindparam('row_id'))
        .values(embedding=bindparam('vector'), embedding_model=EMBEDDING_MODEL, embedding_input_hash=bindparam('digest'))
    )
    for start in range(0, len(rows), BATCH_SIZE):
        batch = rows[start:start + BATCH_SIZE]
        vectors = embedder.embed_passages([text for _, text, _ in batch])
        with database.begin() as conn:
            conn.execute(statement, [
                {'row_id': row_id, 'vector': vector, 'digest': digest}
                for (row_id, _, digest), vector in zip(batch, vectors, strict=True)
            ])
        report(f'{start + len(batch)}/{len(rows)} embedded')
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', help='count the rows that need an embedding, change nothing')
    args = parser.parse_args(argv)
    try:
        if args.dry_run:
            with engine().connect() as conn:
                check_schema(conn)
                print(f'{len(outdated_rows(conn))} row(s) need an embedding. Nothing was changed.')
        else:
            print(f'Done: {generate(engine(), Embedder())} row(s) updated.')
    except ValidationError:
        print('ERROR: DATABASE_URL is missing or invalid; see .env.example', file=sys.stderr)
        return 1
    except (RuntimeError, SQLAlchemyError) as exc:
        print(f'ERROR: {getattr(exc, "orig", None) or exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
