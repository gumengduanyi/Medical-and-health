from app.services.ocr.ocr_service import _fields_from_table_html


def test_english_headers_select_current_result_not_previous_result():
    fields = _fields_from_table_html('''<table>
        <tr><td>TEST</td><td>Result</td><td>Previous Result</td><td>Date</td><td>Units</td><td>Ref Interval</td></tr>
        <tr><td>Example A</td><td>95</td><td>98</td><td>04/01/2026</td><td>mg/dL</td><td>70-99</td></tr>
        <tr><td>Example B</td><td>5.8</td><td>6.0</td><td>04/01/2026</td><td>%</td><td>&lt;5.7</td></tr>
    </table>''')
    assert len(fields) == 2
    assert [(f['label'], f['value'], f['unit'], f['reference'], f['flag']) for f in fields] == [
        ('Example A', '95', 'mg/dL', '70-99', ''),
        ('Example B', '5.8', '%', '<5.7', ''),
    ]


def test_previous_result_alone_is_not_a_current_result_header():
    assert _fields_from_table_html('''<table>
        <tr><th>Test</th><th>Previous Result</th><th>Units</th></tr>
        <tr><td>Example</td><td>98</td><td>mg/dL</td></tr>
    </table>''') == []


def test_duplicate_result_headers_do_not_silently_select_last_column():
    for header in ('Result', '结果'):
        assert _fields_from_table_html(f'''<table>
            <tr><th>项目</th><th>{header}</th><th>{header}</th><th>单位</th></tr>
            <tr><td>示例项目</td><td>1.7</td><td>9.8</td><td>mg/L</td></tr>
        </table>''') == []


def test_shifted_reference_in_unit_column_is_not_returned_or_guessed():
    assert _fields_from_table_html('''<table>
        <tr><td>Test</td><td>Result</td><td>Previous Result</td><td>Date</td><td>Units</td><td>Ref Interval</td></tr>
        <tr><td>Example</td><td>7.1</td><td>04/01/2026</td><td>g/dL</td><td>6.1-8.1</td><td>7.2</td></tr>
        <tr><td>Example B</td><td>g/dL</td><td>3.5-5.0</td><td>4.3</td><td>4.2</td><td>04/01/2026</td></tr>
    </table>''') == []


def test_date_in_reference_column_is_not_a_reference_range():
    assert _fields_from_table_html('''<table>
        <tr><th>项目</th><th>结果</th><th>单位</th><th>参考范围</th></tr>
        <tr><td>示例项目</td><td>1.7</td><td>mg/L</td><td>04/01/2026</td></tr>
    </table>''') == []


def test_valid_units_and_blank_units_keep_existing_behavior():
    for unit in ('mg/L', '10^9/L', 'mL/min/1.73m2', 'ratio', '个/μL', '', '1', '-', '—'):
        fields = _fields_from_table_html(f'''<table>
            <tr><th>项目</th><th>结果</th><th>单位</th><th>参考范围</th></tr>
            <tr><td>示例项目</td><td>1.70</td><td>{unit}</td><td>1-10</td></tr>
        </table>''')
        assert len(fields) == 1
        assert fields[0]['value'] == '1.70'
        assert fields[0]['unit'] == unit


def test_checkbox_history_is_not_interpreted_as_numeric_report():
    assert _fields_from_table_html('''<table>
        <tr><td>Medical history</td><td>Yes</td><td>No</td></tr>
        <tr><td>Condition code 10</td><td>X</td><td></td></tr>
    </table>''') == []


def test_table_boundaries_reset_header_mapping():
    fields = _fields_from_table_html('''
        <table><tr><td>Test</td><td>Result</td></tr><tr><td>A</td><td>1</td></tr></table>
        <table><tr><td>Unlabelled item</td><td>99</td></tr></table>
    ''')
    assert [(f['label'], f['value']) for f in fields] == [('A', '1')]
