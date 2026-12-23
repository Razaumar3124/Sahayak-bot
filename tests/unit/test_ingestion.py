import json

from app.ingestion.load import load_records
from app.ingestion.reader import dataset_of, read_rows
from app.utils.labels import normalize_labels
from app.utils.links import build_links
from tests.helpers import make_row, make_scheme


def test_labels_merge_plurals_and_keep_order():
    assert normalize_labels('beneficiary_types', ['student', 'women', 'students']) == ['students', 'women']


def test_links_are_labelled_and_failures_marked():
    links = build_links(
        {'sources': 'Guide | https://a.gov.in/g.pdf', 'url_validation_failed': 'Old | https://a.gov.in/x [Timeout]\n'
         'Local | file:///C:/x.pdf [Invalid file URL]'},
        'https://a.gov.in/page',
    )
    assert links == [
        {'label': 'Guide', 'url': 'https://a.gov.in/g.pdf', 'status': 'unchecked'},
        {'label': 'Old', 'url': 'https://a.gov.in/x', 'status': 'failed', 'reason': 'Timeout'},
        {'label': None, 'url': 'https://a.gov.in/page', 'status': 'unchecked'},
    ]


def test_common_id_includes_dataset(tmp_path):
    assert dataset_of('zilla_parishad_schemes_mar.csv') == dataset_of('zilla_parishad_schemes_eng.csv')
    assert make_row(tmp_path, 'mahamandal').common_scheme_id == 'mahamandal:7'


def test_load_rejects_marathi_rows_sharing_an_id(tmp_path):
    path = tmp_path / 'demo_schemes_mar.csv'
    path.write_text('id,common_id,scheme_name\n1,7,योजना\n2,7,दुसरी\n3,8,तिसरी\n', encoding='utf-8')
    records = [
        {'row_key': row.key, 'fingerprint': row.fingerprint, 'scheme': make_scheme(row).model_dump(mode='json')}
        for row in read_rows(path)
    ]
    result = tmp_path / 'out.json'
    result.write_text(json.dumps({'source_file': path.name, 'records': records}), encoding='utf-8')
    valid, problems = load_records(result, tmp_path)
    assert [row.key for row, _ in valid] == ['demo_schemes_mar.csv:3']
    assert len(problems) == 2
    valid, _ = load_records(result, tmp_path, {'demo_schemes_mar.csv:1': 'demo_schemes_eng.csv:1'})
    assert len(valid) == 2
