from copy import deepcopy

import pytest

from app.services.ocr.ocr_service import (
    _extract_table_fields, _fields_from_table_html, _table_html_from_geometry,
)


def table_fixture():
    rows = [
        ['Test', 'Result', 'Previous Result', 'Units', 'Ref Interval'],
        ['Example A', '7.1', '7.2', 'g/dL', '6.1-8.1'],
        ['Example B', '5.8', '6.0', '%', '<5.7'],
    ]
    cells, texts, polygons = [], [], []
    for row_index, row in enumerate(rows):
        for column_index, text in enumerate(row):
            x, y = column_index * 110, row_index * 60
            cells.append([x, y, x + 100, y + 50])
            texts.append(text)
            polygons.append([[x + 10, y + 10], [x + 90, y + 10],
                             [x + 90, y + 40], [x + 10, y + 40]])
    return {
        'cell_box_list': cells,
        'table_ocr_pred': {'rec_texts': texts, 'rec_polys': polygons},
        'pred_html': '<table><tr><td>Test</td><td>Result</td></tr>'
                     '<tr><td>Example A</td><td>999</td></tr></table>',
    }


def test_geometry_restores_columns_and_escapes_reference_operators(tmp_path):
    table = table_fixture()
    table['cell_box_list'].reverse()
    table['table_ocr_pred']['rec_texts'].reverse()
    table['table_ocr_pred']['rec_polys'].reverse()
    html = _table_html_from_geometry(table)
    assert html is not None and '&lt;5.7' in html
    fields = _extract_table_fields({'table_res_list': [table]}, str(tmp_path))
    assert [(f['label'], f['value'], f['unit'], f['reference']) for f in fields] == [
        ('Example A', '7.1', 'g/dL', '6.1-8.1'),
        ('Example B', '5.8', '%', '<5.7'),
    ]
    assert [f['flag'] for f in fields] == ['', '']


def test_geometry_preserves_identical_results_and_multiline_headers():
    table = table_fixture()
    ocr = table['table_ocr_pred']
    ocr['rec_texts'][6] = ocr['rec_texts'][11] = '1.70'
    ocr['rec_texts'][0] = 'Test'
    ocr['rec_texts'][4] = 'Ref'
    ocr['rec_polys'][4] = [[450, 5], [530, 5], [530, 20], [450, 20]]
    ocr['rec_texts'].append('Interval')
    ocr['rec_polys'].append([[450, 25], [530, 25], [530, 40], [450, 40]])
    fields = _fields_from_table_html(_table_html_from_geometry(table))
    assert [f['value'] for f in fields] == ['1.70', '1.70']
    assert fields[0]['reference'] == '6.1-8.1'


@pytest.mark.parametrize('mutation', [
    'missing_polygon', 'nonfinite', 'boolean', 'inverted_box', 'outside_text',
    'overlap', 'missing_cell', 'shifted_column', 'bad_polygon', 'empty_texts',
    'nonstring_text', 'flat_polygon',
])
def test_unreliable_geometry_is_not_used(mutation):
    table = table_fixture()
    ocr = table['table_ocr_pred']
    if mutation == 'missing_polygon':
        ocr['rec_polys'].pop()
    elif mutation == 'nonfinite':
        table['cell_box_list'][0][0] = float('nan')
    elif mutation == 'boolean':
        table['cell_box_list'][0][0] = False
    elif mutation == 'inverted_box':
        table['cell_box_list'][0][2] = -1
    elif mutation == 'outside_text':
        ocr['rec_polys'][6] = [[900, 900], [910, 900], [910, 910], [900, 910]]
    elif mutation == 'overlap':
        table['cell_box_list'][1] = deepcopy(table['cell_box_list'][0])
    elif mutation == 'missing_cell':
        table['cell_box_list'].pop()
    elif mutation == 'shifted_column':
        table['cell_box_list'][-1][0] += 60
        table['cell_box_list'][-1][2] += 60
    elif mutation == 'bad_polygon':
        ocr['rec_polys'][0][0] = [1]
    elif mutation == 'empty_texts':
        ocr['rec_texts'] = []
    elif mutation == 'nonstring_text':
        ocr['rec_texts'][0] = 123
    elif mutation == 'flat_polygon':
        ocr['rec_polys'][0] = [[0, 1]] * 4
    assert _table_html_from_geometry(table) is None


def test_ambiguous_cell_membership_is_not_guessed():
    table = table_fixture()
    table['cell_box_list'][0][2] = 115
    table['table_ocr_pred']['rec_polys'][0] = [[110, 10], [114, 10], [114, 40], [110, 40]]
    assert _table_html_from_geometry(table) is None


def test_invalid_geometry_preserves_existing_html_path(tmp_path):
    table = table_fixture()
    table['table_ocr_pred']['rec_polys'].pop()
    fields = _extract_table_fields({'table_res_list': [table]}, str(tmp_path))
    assert [(f['label'], f['value']) for f in fields] == [('Example A', '999')]


def test_non_report_geometry_does_not_replace_report_html(tmp_path):
    table = table_fixture()
    table['table_ocr_pred']['rec_texts'][0] = 'History'
    table['table_ocr_pred']['rec_texts'][1] = 'Yes'
    fields = _extract_table_fields({'table_res_list': [table]}, str(tmp_path))
    assert [(f['label'], f['value']) for f in fields] == [('Example A', '999')]
