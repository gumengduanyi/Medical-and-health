import pytest

from app.services.ocr.ocr_service import _extract_medicine_fields


def values(texts):
    return {field['label']: field['value'] for field in _extract_medicine_fields(texts)}


@pytest.mark.parametrize('texts,expected', [
    (['药品名称：测试片', '规格：10mg', '生产企业：测试药厂', '批准文号：国药准字H12345678'],
     {'药品名称': '测试片', '规格': '10mg', '生产企业': '测试药厂', '批准文号': '国药准字H12345678'}),
    (['藥品名稱：測試錠', '規格：10毫克', '製造商：測試藥廠', '許可證字號：衛署藥製字第012345號'],
     {'药品名称': '測試錠', '规格': '10毫克', '制造商': '測試藥廠', '批准文号': '衛署藥製字第012345號'}),
    (['DRUG NAME: Example Tablets', 'STRENGTH: 10 mg', 'Manufactured by: Example Pharma Ltd.',
      'Registration No.: AB1234', 'EXP: 2028-12-31', 'LOT: AB123'],
     {'药品名称': 'Example Tablets', '规格': '10 mg', '生产厂家': 'Example Pharma Ltd.',
      '批准文号': 'AB1234', '有效期': '2028-12-31', '批号': 'AB123'}),
    (['通用名稱：測試膠囊 商品名稱：品牌甲 規格：20mg'],
     {'通用名称': '測試膠囊', '商品名称': '品牌甲', '规格': '20mg'}),
    (['Generic Name: Example Drug Brand Name: ExampleBrand Strength: 10mg'],
     {'通用名称': 'Example Drug', '商品名称': 'ExampleBrand', '规格': '10mg'}),
    (['藥品名稱', '測試錠', '規格', '10毫克', '製造商', '測試藥廠'],
     {'药品名称': '測試錠', '规格': '10毫克', '制造商': '測試藥廠'}),
    (['Product Name', 'Example Tablets', 'Strength', '10mg', 'Batch No.', 'B-123'],
     {'药品名称': 'Example Tablets', '规格': '10mg', '批号': 'B-123'}),
    (['药品名称测试片', '规格10mg'], {'药品名称': '测试片', '规格': '10mg'}),
    (['藥品名稱測試錠', '規格10毫克'], {'药品名称': '測試錠', '规格': '10毫克'}),
])
def test_multilingual_labels_use_existing_canonical_field_names(texts, expected):
    actual = values(texts)
    for label, value in expected.items():
        assert actual[label] == value
    assert all(field['status'] == 'pending' for field in _extract_medicine_fields(texts))


@pytest.mark.parametrize('texts,name,strength', [
    (['阿司匹林肠溶片', '100毫克'], '阿司匹林肠溶片', '100毫克'),
    (['阿司匹林腸溶錠', '100毫克'], '阿司匹林腸溶錠', '100毫克'),
    (['通樂浣腸液', '20ccX10'], '通樂浣腸液', '20ccX10'),
    (['滋胃素散', '100gm'], '滋胃素散', '100gm'),
    (['消化保胃散', '60公克'], '消化保胃散', '60公克'),
    (['Panadol 500mg'], 'Panadol', '500mg'),
    (['Example Drug', '125mg/5mL'], 'Example Drug', '125mg/5mL'),
    (['Example Tablets', '10mg'], 'Example Tablets', '10mg'),
    (['Example oral suspension', '125mg/5mL'], 'Example oral suspension', '125mg/5mL'),
    (['Drug Name: Example Tablets 10 mg'], 'Example Tablets', '10mg'),
])
def test_unlabelled_names_and_adjacent_strengths(texts, name, strength):
    actual = values(texts)
    assert actual['药品名称'] == name
    assert actual['规格'] == strength
    assert not any(label in actual for label in ('用法', '用量', '用法用量'))


@pytest.mark.parametrize('texts', [
    ['Ingredients:', 'Example ingredient', '100mg'],
    ['Each tablet contains Example ingredient 100mg'],
    ['主成分：测试物质100mg', '另一物质50mg'],
    ['gsk', 'Vnr 057965', '500mg', '30'],
    ['Net weight 100gm'],
    ['Tablets', '100mg'],
    ['用法用量！', '宣菌市明二路240號'],
    ['Some noise', '日（191.6mg）'],
])
def test_noise_and_ingredient_amounts_are_not_medicine_identity(texts):
    actual = values(texts)
    assert not any(label in actual for label in ('药品名称', '通用名称', '商品名称', '规格'))
    assert actual.get('用法用量') != '宣菌市明二路240號'


def test_explicit_name_wins_over_other_unlabelled_candidates():
    actual = values(['商品名稱：指定品牌', '其他膠囊', '500mg'])
    assert actual['商品名称'] == '指定品牌'
    assert '药品名称' not in actual
    assert '规格' not in actual


def test_label_only_does_not_consume_the_next_label():
    actual = values(['藥品名稱', '規格：10mg'])
    assert '药品名称' not in actual
    assert actual['规格'] == '10mg'


def test_unlabelled_approval_numbers_keep_the_original_script():
    for approval in ('国药准字H12345678', '國藥準字H12345678', '內衛成製字第001162號'):
        assert values([approval])['批准文号'] == approval


def test_english_company_is_not_a_medicine_name():
    company = 'CHUNG MEI PHARMACEUTICAL CO. LTD.'
    actual = values([company, '100mg'])
    assert actual['生产厂家'] == company
    assert '药品名称' not in actual


def test_punctuation_only_label_value_is_not_a_dosage():
    assert '用法用量' not in values(['用法用量！'])


def test_explicit_direction_is_preserved_not_generated_from_strength():
    actual = values(['Drug Name: Example', 'Strength: 10mg', 'Directions: See leaflet'])
    assert actual['用法'] == 'See leaflet'
    assert actual['规格'] == '10mg'


def test_multiple_fields_on_one_line_do_not_swallow_each_other():
    actual = values(['藥品名稱：測試錠；規格：10mg；批號：ABC123；有效期至：2028-12-31'])
    assert actual['药品名称'] == '測試錠'
    assert actual['规格'] == '10mg'
    assert actual['批号'] == 'ABC123'
    assert actual['有效期'] == '2028-12-31'


def test_explicit_strength_takes_precedence_over_name_suffix():
    actual = values(['Drug Name: Example Tablets 10mg', 'Strength: 20mg'])
    assert actual['药品名称'] == 'Example Tablets'
    assert actual['规格'] == '20mg'


def test_english_label_boundaries_do_not_cut_words():
    actual = values(['Product Name: Lotrel', 'Strength: 10mg', 'LOT: XY123'])
    assert actual['药品名称'] == 'Lotrel'
    assert actual['批号'] == 'XY123'


def test_ingredient_amount_after_labelled_direction_is_not_a_name():
    actual = values(['Directions: See leaflet', 'Example ingredient 100mg'])
    assert '药品名称' not in actual


def test_two_character_chinese_dosage_form_is_supported():
    assert values(['药丸', '10毫克'])['药品名称'] == '药丸'


@pytest.mark.parametrize('texts,name,strength', [
    (['维生素B12片', '0.5mg'], '维生素B12片', '0.5mg'),
    (['維生素B12錠', '0.5mg'], '維生素B12錠', '0.5mg'),
    (['Vitamin B12', '0.5mg'], 'Vitamin B12', '0.5mg'),
    (['Example Cream 1%'], 'Example Cream', '1%'),
])
def test_names_with_digits_and_percentage_strengths(texts, name, strength):
    actual = values(texts)
    assert actual['药品名称'] == name
    assert actual['规格'] == strength


def test_dosage_form_is_not_a_dosing_instruction():
    actual = values(['Dosage form: Tablets', 'Product Name: Example'])
    assert '用量' not in actual
    assert actual['药品名称'] == 'Example'


def test_ingredient_heading_does_not_promote_dosage_form_to_name():
    actual = values(['Ingredients', 'Example Tablets', '100mg'])
    assert '药品名称' not in actual
    assert '规格' not in actual


@pytest.mark.parametrize('code', ['Vnr 057965', 'NDC 12345-6789', 'EAN 1234567890123', 'SKU ABC123'])
def test_product_identifiers_are_not_inferred_names(code):
    actual = values([code, '500mg'])
    assert '药品名称' not in actual
    assert '规格' not in actual


def test_batch_value_containing_lot_is_not_consumed_as_another_label():
    actual = values(['药品名称：测试片', '批号：LOT-001', 'Batch No.: LOT-002'])
    assert actual['批号'] == 'LOT-001'


def test_abbreviated_date_labels_do_not_include_date_in_value():
    actual = values(['EXP. DATE: 2028-12-31', 'MFG. DATE: 2026-01-01'])
    assert actual['有效期'] == '2028-12-31'
    assert actual['生产日期'] == '2026-01-01'


@pytest.mark.parametrize('text,name,strength', [
    ('Panadol 500mg tablets', 'Panadol', '500mg'),
    ('Example Drug 10 mg capsules', 'Example Drug', '10mg'),
])
def test_strength_followed_by_dosage_form(text, name, strength):
    actual = values([text])
    assert actual['药品名称'] == name
    assert actual['规格'] == strength


def test_fullwidth_ascii_is_normalised_without_converting_traditional_names():
    actual = values(['藥品名稱：維生素Ｂ１２錠', '規格：０．５ｍｇ', '批號：ＡＢＣ１２３'])
    assert actual['药品名称'] == '維生素B12錠'
    assert actual['规格'] == '0.5mg'
    assert actual['批号'] == 'ABC123'


def test_number_or_strength_alone_is_not_a_labelled_name():
    for text in ('药品名称：500mg', 'Drug Name: 1234'):
        actual = values([text])
        assert '药品名称' not in actual


@pytest.mark.parametrize('dose_text', [None, 'Directions: See leaflet'])
def test_confirmation_preserves_identity_and_batch_without_strength_as_dose(monkeypatch, dose_text):
    from app.schemas.models import OcrConfirmRequest
    from app.services.medicines import medicine_management
    from app.services.ocr.ocr_service import confirm_ocr_result

    texts = ['藥品名稱：測試錠', '規格：10mg', '製造商：測試藥廠',
             '許可證字號：TEST123', '批號：B123']
    if dose_text:
        texts.append(dose_text)
    captured = []

    def create(owner_id, medicine):
        captured.append((owner_id, medicine))
        return medicine

    monkeypatch.setattr(medicine_management, 'create_medicine', create)
    payload = OcrConfirmRequest(confirmed=True, sourceType='medicine',
                                fields=_extract_medicine_fields(texts), texts=texts)
    result = confirm_ocr_result(payload, owner_id='owner-fixture')
    assert captured[0][0] == 'owner-fixture'
    assert result.medicine.name == '測試錠'
    assert result.medicine.specification == '10mg'
    assert result.medicine.manufacturer == '測試藥廠'
    assert result.medicine.approval_number == 'TEST123'
    assert result.medicine.batch_number == 'B123'
    assert result.medicine.dose == ('See leaflet' if dose_text else '')
    assert result.medicine.stock == 0
