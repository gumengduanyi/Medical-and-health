from app.services.health.health_score import calculate_reference_range_score


def test_reference_score_is_unavailable_without_complete_latest_metrics():
    result = calculate_reference_range_score([{
        'id': 'record-1', 'date': '2026-01-01', 'status': '已确认', 'items': [
            {'label': '无单位', 'value': '2', 'unit': '', 'reference': '0-3'},
            {'label': '无范围', 'value': '2', 'unit': 'mmol/L', 'reference': '', 'status': 'normal'},
            {'label': '非数值', 'value': '未见异常', 'unit': 'mmol/L', 'reference': '0-3'},
        ],
    }])

    assert result['score'] is None
    assert result['available'] is False
    assert result['scored_count'] == 0
    assert result['latest_count'] == 3
    assert result['unscored_count'] == 3
    assert len(result['unscored_items']) == 3
    assert any('缺少单位' in item['reason'] for item in result['unscored_items'])
    assert any('缺少参考范围' in item['reason'] for item in result['unscored_items'])


def test_reference_score_supports_one_sided_limits():
    result = calculate_reference_range_score([{
        'id': 'record-1', 'date': '2026-01-01', 'status': '已确认', 'items': [
            {'label': '上限项目', 'value': '5', 'unit': 'mmol/L', 'reference': '<=5'},
            {'label': '下限项目', 'value': '3', 'unit': 'mmol/L', 'reference': '≥3'},
        ],
    }])

    assert result['score'] == 100
    assert result['in_range_count'] == 2
