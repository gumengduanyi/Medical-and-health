import pytest

from app.services.ocr import ocr_service


@pytest.mark.parametrize('enabled', [False, True])
def test_medicine_orientation_is_passed_to_resident_engine(tmp_path, monkeypatch, enabled):
    monkeypatch.setattr(ocr_service.settings, 'ocr_medicine_use_orientation', enabled)

    def fake_run(python, kind, image_path, output_dir, config, timeout):
        assert python == ocr_service.settings.ocr_python
        assert kind == 'medicine'
        assert config['use_orientation'] is enabled
        assert config['max_side'] == ocr_service.settings.ocr_max_side
        assert config['max_pixels'] == ocr_service.settings.ocr_max_image_pixels
        assert timeout == ocr_service.settings.ocr_medicine_timeout_seconds
        return {'raw': [], 'output_dir': str(output_dir)}

    monkeypatch.setattr(ocr_service, 'run_resident_ocr', fake_run)
    result = ocr_service._run_text_ocr(tmp_path / 'image.jpg')
    assert result['raw'] == []


def test_medicine_direction_metadata_reaches_scan_result(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr_service, '_run_text_ocr', lambda image: {
        'raw': [{'width': 800, 'height': 1200,
                 'doc_preprocessor_res': {'angle': 90},
                 'overall_ocr_res': {'rec_texts': ['药品名称：测试片'], 'rec_scores': [0.9]}}],
        'output_dir': str(tmp_path),
    })
    result = ocr_service._scan_image_path(tmp_path / 'image.jpg', source_type='medicine')
    assert result['page']['angle'] == 90
    assert result['fields'][0]['value'] == '测试片'


@pytest.mark.parametrize('model', ['off', 'mobile', 'server'])
def test_crop_model_and_module_path_reach_engine(tmp_path, monkeypatch, model):
    monkeypatch.setattr(ocr_service.settings, 'ocr_medicine_crop_model', model)

    def fake_run(python, kind, image_path, output_dir, config, timeout):
        assert config['crop_model'] == model
        return {'raw': [], 'output_dir': str(output_dir)}

    monkeypatch.setattr(ocr_service, 'run_resident_ocr', fake_run)
    assert ocr_service._run_text_ocr(tmp_path / 'image.jpg')['raw'] == []


def test_local_alternatives_are_returned_but_never_applied(tmp_path, monkeypatch):
    alternatives = [{'originalText': 'Unclear', 'model': 'mobile', 'box': [1, 1, 100, 30],
                     'alternatives': [{'text': 'Different Drug', 'score': .99}],
                     'needsReview': True, 'applied': False}]
    monkeypatch.setattr(ocr_service, '_run_text_ocr', lambda _: {
        'raw': [{'overall_ocr_res': {'rec_texts': ['药品名称：测试片']},
                 'localRecognition': alternatives}], 'output_dir': str(tmp_path)})
    result = ocr_service._scan_image_path(tmp_path / 'image.jpg', source_type='medicine')
    assert result['localRecognition'] == alternatives
    assert result['fields'][0]['value'] == '测试片'
    assert result['texts'] == ['药品名称：测试片']
