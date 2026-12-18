import pytest

from app.services.ocr import ocr_service


@pytest.mark.parametrize('texts,expected', [
    (['药品名称：测试片', '规格：10mg', '生产厂家：测试药厂', '有效期：2028-12-31'],
     [('药品名称', '测试片'), ('规格', '10mg'), ('生产厂家', '测试药厂')]),
    (['藥品名稱：測試錠', '規格：20mg', '製造商：測試藥廠', '批號：ABC123'],
     [('药品名称', '測試錠'), ('规格', '20mg'), ('生产厂家', '測試藥廠')]),
    (['Product Name: Example Tablets', 'Strength: 30mg', 'Manufacturer: Example Pharma'],
     [('药品名称', 'Example Tablets'), ('规格', '30mg'), ('生产厂家', 'Example Pharma')]),
    (['商品名称：品牌甲', '通用名称：测试片', '规格：10mg'],
     [('药品名称', '测试片'), ('规格', '10mg')]),
])
def test_medicine_scan_returns_only_requested_identity_fields(monkeypatch, tmp_path, texts, expected):
    monkeypatch.setattr(ocr_service, '_run_text_ocr', lambda _: {
        'raw': [{'overall_ocr_res': {'rec_texts': texts}}], 'output_dir': str(tmp_path)})
    result = ocr_service._scan_image_path(tmp_path / 'box.jpg', source_type='medicine')
    assert result['fields'] == [{'label': label, 'value': value, 'status': 'pending'} for label, value in expected]
    assert result['extractionScope'] == 'medicine_identity'
    assert result['needsReview'] is True
    assert result['reviewReason'] == ''
    assert result['texts'] == texts


@pytest.mark.parametrize('texts,reason', [
    (['规格：10mg', '批号：ABC123'], 'name_not_found'),
    (['药品名称：测试片', '药品名称：另一胶囊'], 'multiple_medicine_names'),
    ([], 'name_not_found'),
])
def test_unresolved_name_has_no_structured_fields(monkeypatch, tmp_path, texts, reason):
    monkeypatch.setattr(ocr_service, '_run_text_ocr', lambda _: {
        'raw': [{'overall_ocr_res': {'rec_texts': texts}}], 'output_dir': str(tmp_path)})
    result = ocr_service._scan_image_path(tmp_path / 'box.jpg', source_type='medicine')
    assert result['fields'] == []
    assert result['reviewReason'] == reason
    assert result['extractionScope'] == 'medicine_identity'
    assert '药名' in result['message'] or '多个药品' in result['message']


def test_report_scan_keeps_report_fields(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr_service, '_run_ppstructure', lambda _: {
        'raw': [{'overall_ocr_res': {'rec_texts': ['示例指标', '1.70', 'mg/L', '0-10']}}],
        'output_dir': str(tmp_path)})
    result = ocr_service._scan_image_path(tmp_path / 'report.jpg', source_type='report')
    assert result['fields'][0]['label'] == '示例指标'
    assert result['fields'][0]['value'] == '1.70'
    assert result['fields'][0]['unit'] == 'mg/L'
    assert 'extractionScope' not in result


@pytest.mark.parametrize('texts', [
    ['药品名称：测试片'],
    ['药品名称：测试片', '规格：编码11568623', '上市许可持有人：另一公司'],
])
def test_missing_or_invalid_identity_is_not_invented(monkeypatch, tmp_path, texts):
    monkeypatch.setattr(ocr_service, '_run_text_ocr', lambda _: {
        'raw': [{'overall_ocr_res': {'rec_texts': texts}}], 'output_dir': str(tmp_path)})
    result = ocr_service._scan_image_path(tmp_path / 'box.jpg', source_type='medicine')
    assert result['fields'] == [{'label': '药品名称', 'value': '测试片', 'status': 'pending'}]


def test_conflicting_products_do_not_mix_manufacturer_and_strength(monkeypatch, tmp_path):
    texts = ['药品名称：测试片', '规格：10mg', '生产厂家：测试药厂',
             '药品名称：另一胶囊', '规格：20mg', '生产厂家：另一药厂']
    monkeypatch.setattr(ocr_service, '_run_text_ocr', lambda _: {
        'raw': [{'overall_ocr_res': {'rec_texts': texts}}], 'output_dir': str(tmp_path)})
    result = ocr_service._scan_image_path(tmp_path / 'box.jpg', source_type='medicine')
    assert result['fields'] == []
    assert result['reviewReason'] == 'multiple_medicine_names'


def test_scan_does_not_restore_unrequested_packaging_fields(monkeypatch, tmp_path):
    texts = ['药品名称：测试片', '规格：10mg', '生产厂家：测试药厂',
             '用法：参阅说明书', '批号：ABC123', '有效期：2028-12-31',
             '批准文号：国药准字H12345678']
    monkeypatch.setattr(ocr_service, '_run_text_ocr', lambda _: {
        'raw': [{'overall_ocr_res': {'rec_texts': texts}}], 'output_dir': str(tmp_path)})
    result = ocr_service._scan_image_path(tmp_path / 'box.jpg', source_type='medicine')
    assert [field['label'] for field in result['fields']] == ['药品名称', '规格', '生产厂家']
    assert all(field['status'] == 'pending' for field in result['fields'])
