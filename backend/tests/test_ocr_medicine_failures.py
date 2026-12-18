from copy import deepcopy

import pytest

from app.schemas.models import OcrConfirmRequest
from app.services.ocr import ocr_service


def values(texts, page=None):
    return {f['label']: f['value'] for f in ocr_service._extract_medicine_fields(texts, page)}


@pytest.mark.parametrize('text,expected', [
    ('【规格】0.65克', '0.65克'), ('【規格】 20mg', '20mg'),
    ('规格：每瓶装10毫升', '10毫升'), ('Strength: 125mg/5mL', '125mg/5mL'),
    ('规格：0.5g×20片', '0.5g×20片'), ('Strength: 1%', '1%'),
])
def test_strength_is_cleaned_and_validated_as_complete_value(text, expected):
    assert values([text])['规格'] == expected


@pytest.mark.parametrize('text', [
    '规格：编码11568623', '规格：10309125', 'Strength: 10mg garbage',
    '规格：价格20元', '规格：日期2028-12-31', '规格：200mg/kg/day',
])
def test_non_strength_values_are_not_autofilled(text):
    assert '规格' not in values([text])


def test_section_title_does_not_consume_unrelated_column():
    result = values(['【药品名称】', '150mg/kg的急性药物过量与肝毒性无关。',
                     '通用名称：测试缓释片', '【规格】0.65克',
                     '【生产企业】', '20.药物过量'])
    assert '药品名称' not in result
    assert '生产企业' not in result
    assert result['通用名称'] == '测试缓释片'
    assert result['规格'] == '0.65克'


def test_complete_inline_name_and_amount_outrank_adjacent_noise():
    result = values(['neligtor', '800mg', 'color (E171, E172)', 'Ibuprofen 800mg'])
    assert result['药品名称'] == 'Ibuprofen'
    assert result['规格'] == '800mg'


def test_repeated_brand_is_preserved_without_inventing_strength():
    result = values(['Panadol', 'TABLETS', 'Each tablet contains PARACETAMOL 500mg', 'Panadol'])
    assert result['药品名称'] == 'Panadol'
    assert '规格' not in result


@pytest.mark.parametrize('texts', [
    ['e mthele', '45.0%'], ['OCeml', '15%'], ['齊丸'],
    ['白花油', 'PAK FAH YEOW', '白花油', '台湾代理'],
])
def test_ambiguous_noise_and_store_signs_are_not_product_identity(texts):
    assert '药品名称' not in values(texts)


@pytest.mark.parametrize('texts', [
    ['复方石韦片', '大败毒胶囊', '批准文号：国药准字Z12345678', '规格：10mg'],
    ['药品名称：测试片', '药品名称：另一胶囊', '规格：10mg'],
    ['和兴白花油', '另一驱风油', '规格：每瓶装10毫升'],
    ['和兴白花油', '另一驱风油'],
])
def test_multiple_names_do_not_merge_identity_fields(texts):
    fields = ocr_service._extract_medicine_fields(texts)
    assert len(fields) == 1 and fields[0]['label'] == '识别文本'
    assert fields[0]['needsReview'] is True
    assert fields[0]['reviewReason'] == 'multiple_medicine_names'


def test_generic_and_brand_names_are_not_automatically_multiple_products():
    result = values(['通用名称：测试片', '商品名称：品牌甲', '规格：10mg'])
    assert result['通用名称'] == '测试片'
    assert result['商品名称'] == '品牌甲'
    assert result['规格'] == '10mg'


def page_fixture():
    return {'overall_ocr_res': {
        'rec_texts': ['EXAMPLEBRAND', 'Paracelamal 500mg 8.P', 'TABLETS', 'LOT: AB123', 'EXP: 2028'],
        'rec_scores': [0.99, 0.87, 0.99, 0.99, 0.99],
        'rec_boxes': [[20, 20, 440, 100], [20, 120, 450, 140], [20, 160, 200, 180],
                      [20, 200, 250, 220], [20, 240, 250, 260]],
    }}


def test_high_confidence_prominent_brand_outranks_ingredient_noise():
    page = page_fixture()
    result = values(page['overall_ocr_res']['rec_texts'], page)
    assert result['药品名称'] == 'EXAMPLEBRAND'
    assert '规格' not in result


@pytest.mark.parametrize('change', ['low_score', 'small_text', 'equal_brands', 'mismatched_arrays', 'nan_box'])
def test_visual_name_requires_reliable_and_unambiguous_metadata(change):
    page = deepcopy(page_fixture())
    ocr = page['overall_ocr_res']
    if change == 'low_score':
        ocr['rec_scores'][0] = 0.6
    elif change == 'small_text':
        ocr['rec_boxes'][0][3] = 40
    elif change == 'equal_brands':
        ocr['rec_texts'].append('OTHERBRAND')
        ocr['rec_scores'].append(0.99)
        ocr['rec_boxes'].append([500, 20, 900, 100])
    elif change == 'mismatched_arrays':
        ocr['rec_scores'].pop()
    elif change == 'nan_box':
        ocr['rec_boxes'][0][0] = float('nan')
    assert ocr_service._medicine_display_name(page) == ''


def test_advertising_is_not_a_brand_even_if_prominent():
    page = page_fixture()
    page['overall_ocr_res']['rec_texts'][0] = 'PAIN RELIEF'
    assert ocr_service._medicine_display_name(page) == ''


def test_multiple_names_surface_warning_and_block_confirm(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr_service, '_run_text_ocr', lambda _: {
        'raw': [{'overall_ocr_res': {'rec_texts': ['药品名称：测试片', '药品名称：另一胶囊']}}],
        'output_dir': str(tmp_path),
    })
    result = ocr_service._scan_image_path(tmp_path / 'image.png', source_type='medicine')
    assert '多个药品' in result['message']
    assert result['fields'] == []
    assert result['reviewReason'] == 'multiple_medicine_names'
    payload = OcrConfirmRequest(confirmed=True, sourceType='medicine', fields=result['fields'],
                                texts=result['texts'], reviewReason=result['reviewReason'])
    with pytest.raises(ValueError, match='多个药品'):
        ocr_service.confirm_ocr_result(payload, owner_id='fixture-owner')


def test_repeated_name_is_not_conflicting_and_keeps_explicit_strength():
    result = values(['药品名称：测试片', '药品名称：测试片', '规格：10mg'])
    assert result['药品名称'] == '测试片'
    assert result['规格'] == '10mg'


def test_scan_passes_engine_geometry_to_candidate_selection(monkeypatch, tmp_path):
    page = page_fixture()
    monkeypatch.setattr(ocr_service, '_run_text_ocr', lambda _: {'raw': [page], 'output_dir': str(tmp_path)})
    result = ocr_service._scan_image_path(tmp_path / 'image.png', source_type='medicine')
    actual = {f['label']: f['value'] for f in result['fields']}
    assert actual['药品名称'] == 'EXAMPLEBRAND'
    assert '规格' not in actual


@pytest.mark.parametrize('page', [None, {}, {'overall_ocr_res': None},
    {'overall_ocr_res': {'rec_texts': ['Example'], 'rec_scores': None, 'rec_boxes': []}}])
def test_missing_geometry_does_not_crash_or_invent_a_display_name(page):
    assert ocr_service._medicine_display_name(page) == ''
