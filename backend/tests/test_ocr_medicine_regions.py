from copy import deepcopy
import sys
from types import SimpleNamespace

import pytest

from app.services.medicines.medicine_ocr_regions import associated_strength, entries, plan_regions, recognise_regions
from app.services.ocr.ocr_service import _extract_medicine_fields, _medicine_strength_value


def page(rows):
    return {'width': 600, 'height': 400, 'overall_ocr_res': {
        'rec_texts': [r[0] for r in rows], 'rec_scores': [r[1] for r in rows],
        'rec_boxes': [r[2] for r in rows],
    }}


def linked(rows):
    return associated_strength(page(rows), 'Example', _medicine_strength_value)


def test_geometry_links_aligned_strength_not_next_text_in_another_column():
    rows = [('Example', .99, [10, 10, 160, 50]),
            ('500mg', .99, [350, 55, 450, 80]), ('10mg', .99, [20, 60, 90, 85])]
    assert linked(rows) == '10mg'
    fields = _extract_medicine_fields(['药品名称：Example', '500mg', '10mg'], page(rows))
    assert next(f['value'] for f in fields if f['label'] == '规格') == '10mg'


def test_no_fallback_to_text_order_when_geometry_has_no_match():
    p = page([('Example', .99, [10, 10, 100, 40]), ('500mg', .99, [350, 60, 450, 90])])
    fields = _extract_medicine_fields(['药品名称：Example', '500mg'], p)
    assert not any(f['label'] == '规格' for f in fields)


def test_same_line_and_right_hand_strength_have_evidence():
    assert linked([('Example 10mg', .99, [10, 10, 210, 40])]) == '10mg'
    assert linked([('Example', .99, [10, 10, 100, 40]), ('10mg', .99, [110, 12, 180, 42])]) == '10mg'


def test_intervening_ingredient_text_prevents_strength_link():
    assert linked([('Example', .99, [10, 10, 160, 40]),
                   ('Ingredients', .99, [10, 45, 170, 65]),
                   ('500mg', .99, [20, 70, 100, 90])]) == ''


def test_conflicting_nearby_strengths_are_not_selected():
    assert linked([('Example', .99, [10, 10, 160, 40]),
                   ('10mg', .99, [10, 45, 75, 65]),
                   ('20mg', .99, [90, 45, 155, 65])]) == ''


def test_low_score_strength_is_not_linked():
    assert linked([('Example', .99, [10, 10, 160, 40]), ('10mg', .70, [10, 45, 90, 65])]) == ''


def test_small_detector_overlap_does_not_hide_a_separate_strength_row():
    assert linked([('Example', .99, [10, 10, 160, 50]),
                   ('10mg', .99, [10, 42, 160, 82])]) == '10mg'


def test_substantial_overlap_is_not_assumed_to_be_a_separate_row():
    assert linked([('Example', .99, [10, 10, 160, 50]),
                   ('10mg', .99, [10, 18, 160, 58])]) == ''


@pytest.mark.parametrize('mutation', ['missing_scores', 'nan_box', 'negative_box', 'bool_score'])
def test_invalid_geometry_is_rejected(mutation):
    p = page([('Example', .99, [10, 10, 160, 40]), ('10mg', .99, [10, 45, 90, 65])])
    o = p['overall_ocr_res']
    if mutation == 'missing_scores': o['rec_scores'].pop()
    elif mutation == 'nan_box': o['rec_boxes'][0][0] = float('nan')
    elif mutation == 'negative_box': o['rec_boxes'][0][0] = -1
    elif mutation == 'bool_score': o['rec_scores'][0] = True
    assert entries(p) == []
    assert associated_strength(p, 'Example', _medicine_strength_value) == ''


def test_retry_plan_is_bounded_nonoverlapping_and_leaves_source_unchanged():
    p = page([('NoisyName', .6, [10, 10, 150, 60]),
              ('Overlap', .6, [15, 15, 145, 55]),
              ('OtherName', .7, [10, 100, 150, 150]),
              ('ThirdName', .8, [10, 200, 150, 250]),
              ('FourthName', .8, [10, 300, 150, 350])])
    original = deepcopy(p)
    plan = plan_regions(p)
    assert len(plan) == 3
    assert len({r['index'] for r in plan}) == 3
    assert p == original


def test_retry_plan_does_not_rescan_high_confidence_or_known_labels():
    p = page([('ClearName', .99, [10, 10, 150, 60]),
              ('manufacturer', .6, [10, 100, 150, 150]),
              ('地址：测试路', .6, [10, 200, 150, 250])])
    assert plan_regions(p) == []
    with pytest.raises(ValueError): plan_regions(p, limit=4)


def test_crop_recognition_preserves_original_and_returns_all_variants(monkeypatch):
    import numpy as np

    class FakeCv:
        INTER_CUBIC = 1
        INTER_AREA = 2
        COLOR_BGR2GRAY = 3
        COLOR_GRAY2BGR = 4

        @staticmethod
        def resize(image, *args, **kwargs):
            return image.copy()

        @staticmethod
        def cvtColor(image, kind):
            return image[:, :, 0].copy() if kind == 3 else np.repeat(image[:, :, None], 3, axis=2)

        @staticmethod
        def createCLAHE(**kwargs):
            return SimpleNamespace(apply=lambda image: image.copy())

    monkeypatch.setitem(sys.modules, 'cv2', FakeCv)
    image = np.arange(400 * 600 * 3, dtype=np.uint8).reshape(400, 600, 3)
    original = image.copy()
    p = page([('NoisyName', .6, [10, 10, 150, 60]),
              ('ClearText', .99, [10, 100, 150, 120]),
              ('ClearText', .99, [10, 150, 150, 170])])
    before = deepcopy(p)
    calls = []

    def predict(crops, **kwargs):
        calls.append((len(crops), kwargs))
        return [SimpleNamespace(json={'res': {'rec_text': 'Candidate', 'rec_score': .95}}) for _ in crops]

    result = recognise_regions(image, p, SimpleNamespace(predict=predict), 'mobile')
    assert calls == [(5, {'batch_size': 1})]
    assert len(result) == 1
    assert [(r['rotationCCW'], r['variant']) for r in result[0]['alternatives']] == [
        (0, 'original'), (0, 'contrast'), (90, 'original'), (180, 'original'), (270, 'original')]
    assert result[0]['needsReview'] is True and result[0]['applied'] is False
    assert len(result[0]['cropSha256']) == 64
    assert p == before and np.array_equal(image, original)
    p['width'] = 601
    with pytest.raises(ValueError, match='dimensions'):
        recognise_regions(image, p, SimpleNamespace(predict=predict), 'mobile')
    assert len(calls) == 1


def test_ambiguous_geometry_does_not_steal_an_explicit_strength():
    p = page([('Example', .99, [10, 10, 160, 50]),
              ('500mg', .99, [350, 55, 450, 80])])
    fields = _extract_medicine_fields(['药品名称：Example', '规格：10mg', '500mg'], p)
    assert next(f['value'] for f in fields if f['label'] == '规格') == '10mg'
