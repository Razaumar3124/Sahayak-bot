"""Check extracted records against their source rows."""

from app.schemas.profile_fields import PROFILE_FIELDS, SUPPORTED_OPERATORS
from app.schemas.scheme import Batch


def _norm(text: str) -> str:
    return ' '.join(text.split())


def _source_text(row, source_field: str) -> str:
    if source_field in row.source_content:
        return row.source_content[source_field]
    if source_field == 'scheme_name':
        return row.scheme_name
    if source_field == 'scheme_url' and row.scheme_url:
        return row.scheme_url
    return ''


def _check_evidence(value: dict, row) -> None:
    quote = _norm(value['quote'])
    if not quote or quote not in _norm(_source_text(row, value['source_field'])):
        raise ValueError(f"Evidence quote not found in source field '{value['source_field']}'")


def _check_condition(value: dict) -> None:
    operator, operand = value['operator'], value.get('value')
    if value['field'] not in PROFILE_FIELDS:
        raise ValueError(f"Unsupported profile field: {value['field']}")
    if operator not in SUPPORTED_OPERATORS:
        raise ValueError(f'Unsupported operator: {operator}')
    if operator in {'in', 'not_in', 'between'} and not isinstance(operand, list):
        raise ValueError('List required for membership/range operator')
    if operator == 'between' and len(operand) != 2:
        raise ValueError('Range requires two values')
    if operator == 'manual_review' and isinstance(operand, str) and isinstance(value.get('evidence'), dict):
        if _norm(operand) == _norm(value['evidence'].get('quote', '')):
            raise ValueError('Manual review value must not duplicate evidence quote verbatim')


def _inspect(value, row) -> None:
    if isinstance(value, dict):
        if 'source_field' in value and 'quote' in value:
            _check_evidence(value, row)
        if 'operator' in value and 'field' in value:
            _check_condition(value)
        for child in value.values():
            _inspect(child, row)
    elif isinstance(value, list):
        for child in value:
            _inspect(child, row)


def validate_batch(batch: Batch, rows) -> Batch:
    by_key = {row.key: row for row in rows}
    if len(batch.records) != len(rows) or {record.row_key for record in batch.records} != set(by_key):
        raise ValueError('Model returned incorrect row keys or count')
    for record in batch.records:
        row = by_key[record.row_key]
        if record.language_code != row.language:
            raise ValueError('Model changed source language')
        _inspect(record.model_dump(), row)
    return batch
