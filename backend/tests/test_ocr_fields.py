from app.services.ocr.ocr_service import (
    _extract_medicine_fields, _extract_report_fields, _extract_texts, _fields_from_table_html,
    _extract_table_fields, _scan_image_path,
)


def test_table_maps_actual_column_order_and_repeated_values():
    fields = _fields_from_table_html('''<table>
        <tr><th>参考区间</th><th>测定值</th><th>项目名称</th><th>单位</th><th>提示</th></tr>
        <tr><td>1-15</td><td>1.70</td><td>胃泌素-17</td><td>pmol/L</td><td>↑</td></tr>
        <tr><td>0-35</td><td>1.70</td><td>糖类抗原125</td><td>U/mL</td><td></td></tr>
        </table>''')
    assert len(fields) == 2
    assert fields[0] == dict(label="胃泌素-17", value="1.70", unit="pmol/L",
                             reference="1-15", flag="↑", status="warning")
    assert fields[1]["label"] == "糖类抗原125"
    assert fields[1]["value"] == "1.70"


def test_table_requires_headers_and_skips_unsupported_spans():
    assert _fields_from_table_html("<table><tr><td>胃泌素-17</td><td>1.70</td></tr></table>") == []
    assert _fields_from_table_html('<table><tr><th colspan="2">项目</th><th>结果</th></tr></table>') == []


def test_table_files_preserve_headers_and_feed_scan(tmp_path, monkeypatch):
    from app.services.ocr import ocr_service
    content = '<html><body><table><tr><td>项目</td><td>结果</td><td>单位</td></tr><tr><td>胃泌素-17</td><td>1.70</td><td>pmol/L</td></tr></table></body></html>'
    path = tmp_path / 'table.html'
    path.write_text(content, encoding='utf-8')
    assert len(_extract_table_fields({}, str(tmp_path))) == 1
    monkeypatch.setattr(ocr_service, '_run_ppstructure', lambda image: {
        'raw': [{'overall_ocr_res': {'rec_texts': ['错误指标', '999']}}],
        'output_dir': str(tmp_path),
    })
    result = _scan_image_path(tmp_path / 'input.jpg')
    assert result['fields'][0]['label'] == '胃泌素-17'
    rendered = path.read_text(encoding='utf-8')
    assert '<thead>' not in rendered
    assert '<td>项目</td><td>结果</td><td>单位</td>' in rendered
    path.unlink()
    assert _scan_image_path(tmp_path / 'input.jpg')['fields'][0]['label'] == '错误指标'


def test_medicine_scan_uses_plain_text_ocr_without_ppstructure(tmp_path, monkeypatch):
    from app.services.ocr import ocr_service

    monkeypatch.setattr(ocr_service, "_run_text_ocr", lambda image: {
        "raw": [{
            "width": 1200,
            "height": 800,
            "overall_ocr_res": {
                "rec_texts": ["药品名称：测试片", "规格：10mg"],
                "rec_scores": [0.98, 0.91],
                "rec_boxes": [[20, 10, 140, 40], [20, 60, 100, 90]],
            },
        }],
        "output_dir": str(tmp_path / "plain-ocr"),
    })
    monkeypatch.setattr(ocr_service, "_run_ppstructure", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("PPStructure must not run for medicine OCR")))

    result = _scan_image_path(tmp_path / "medicine.jpg", source_type="medicine")

    assert result["texts"] == ["药品名称：测试片", "规格：10mg"]
    assert result["fields"][0]["value"] == "测试片"
    assert result["layout"] == []
    assert result["page"] == {"width": 1200, "height": 800, "angle": None, "rotation": 0}
    assert result["outputDir"].endswith("plain-ocr")
    assert "规格、厂家候选" in result["message"]
    assert result["fields"] == [
        {"label": "药品名称", "value": "测试片", "status": "pending"},
        {"label": "规格", "value": "10mg", "status": "pending"},
    ]
    assert result["extractionScope"] == "medicine_identity"


def test_ocr_api_returns_retryable_unavailable_when_queue_is_full(monkeypatch, member_api_db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import ocr
    from app.services.ocr.ocr_service import OcrCapacityError

    app = FastAPI()
    app.include_router(ocr.router, prefix="/api")
    from app.schemas.models import UserProfile
    from app.services.auth.auth_service import get_current_user
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id="ocr-owner")
    monkeypatch.setattr(ocr, "submit_scan_job", lambda *_args, **_kwargs: (_ for _ in ()).throw(OcrCapacityError("OCR busy")))

    from app.schemas.models import UserProfile
    from app.services.auth.auth_service import get_current_user
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id="ocr-owner")
    response = TestClient(app).post("/api/ocr/medicines/scan", files={"file": ("box.png", b"image", "image/png")})

    assert response.status_code == 503
    assert response.headers["retry-after"] == "15"
    assert response.json()["detail"] == "OCR busy"


def test_ocr_queue_rejects_overload_before_saving_upload(monkeypatch, member_api_db):
    from app.services.ocr import ocr_service
    from app.db.models import OcrJobORM
    from app.db import session as db_session

    with db_session.SessionLocal.begin() as session:
        for index in range(2):
            session.add(OcrJobORM(id=f"busy-{index}", owner_id="owner", member_id="member",
                                  source_type="medicine", image_filename=f"asset-{index}",
                                  original_filename="box.png", status="queued", created_at=ocr_service._db_now(session),
                                  lease_token="", attempts=0, result_json="", error=""))

    monkeypatch.setattr(ocr_service, "_save_upload", lambda _: (_ for _ in ()).throw(AssertionError("overloaded requests must not save uploads")))

    try:
        ocr_service.submit_scan_job(None, owner_id="owner")
    except ocr_service.OcrCapacityError as error:
        assert "稍后重试" in str(error)
    else:
        raise AssertionError("expected OCR queue overload error")


def test_ocr_failure_is_persisted_and_readable(monkeypatch, member_api_db):
    from app.services.ocr import ocr_service
    from app.db.models import OcrJobORM
    from app.db import session as db_session
    from datetime import timedelta
    from threading import Event
    from app.db.member_scope import self_member_id

    with db_session.SessionLocal.begin() as session:
        now = ocr_service._db_now(session)
        session.add(OcrJobORM(id="job", owner_id="owner", member_id=self_member_id("owner"), source_type="medicine",
                              image_filename="asset", original_filename="box.png", status="processing",
                              created_at=now, lease_until=now + timedelta(minutes=2), lease_token="token",
                              attempts=1, result_json="", error=""))
    claim = {"id": "job", "token": "token", "image_path": "asset", "original_filename": "box.png", "source_type": "medicine"}
    monkeypatch.setattr(ocr_service, "OCR_WORKER_STOP", Event())
    monkeypatch.setattr(ocr_service, "_scan_image_path", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("private path")))
    ocr_service._run_persisted_job(claim)
    assert ocr_service.get_scan_job("job", "owner")["status"] == "failed"
    assert "private path" not in ocr_service.get_scan_job("job", "owner")["error"]
    with db_session.SessionLocal() as session:
        assert ocr_service._queue_capacity_available(session)


def test_table_prefers_engine_html_over_saved_copy(tmp_path):
    content = '<table><tr><th>项目</th><th>结果</th></tr><tr><td>葡萄糖</td><td>1.2e-3 ↑</td></tr></table>'
    (tmp_path / 'table.html').write_text(content, encoding='utf-8')
    fields = _extract_table_fields({'table_res_list': [{'pred_html': content}]}, str(tmp_path))
    assert len(fields) == 1
    assert fields[0]['value'] == '1.2e-3'
    assert fields[0]['flag'] == '↑'



def test_table_flag_can_be_recovered_only_from_unique_matching_text(tmp_path, monkeypatch):
    from app.services.ocr import ocr_service
    content = '<table><tr><th>项目</th><th>结果</th><th>标记</th></tr><tr><td>胃泌素-17</td><td>16</td><td></td></tr></table>'
    monkeypatch.setattr(ocr_service, '_run_ppstructure', lambda image: {
        'raw': [{'table_res_list': [{'pred_html': content}], 'overall_ocr_res': {
            'rec_texts': ['胃泌素-17', '16', '↑']}}], 'output_dir': str(tmp_path)})
    field = _scan_image_path(tmp_path / 'input.jpg')['fields'][0]
    assert field['flag'] == '↑'
    assert field['flagSource'] == 'ocr_text'
    monkeypatch.setattr(ocr_service, '_extract_texts', lambda page: ['胃泌素-17', '16'])
    field = _scan_image_path(tmp_path / 'input.jpg')['fields'][0]
    assert field['flag'] == ''
    monkeypatch.setattr(ocr_service, '_extract_texts', lambda page: ['胃泌素-17', '16', '↓'])
    monkeypatch.setattr(ocr_service, '_extract_table_fields', lambda page, output: [
        dict(label='胃泌素-17', value='16', reference='', unit='', flag='↑', status='warning')])
    field = _scan_image_path(tmp_path / 'input.jpg')['fields'][0]
    assert field['flag'] == '↑'
    assert field['flagNeedsReview'] is True


def test_numbers_in_names_are_not_results():
    assert _extract_report_fields(["胃泌素-17", "糖类抗原125", "细胞角蛋白19片段", "血脂（7项）"]) == []


def test_split_cells_keep_units_references_and_scientific_values():
    fields = _extract_report_fields([
        "报告日期：2026-08-03", "标记", "检验项目", "单位", "参考范围", "结果",
        "C反应蛋白", "1.2e-3", "mg/L", "0-10",
        "葡萄糖", "mmol/L", "3.9-6.1", "1.70",
        "胃泌素-17", "pmol/L", "1-15", "↑",
        "糖类抗原125", "0.00", "U/mL", "0-35",
        "白细胞计数", "10^9/L", "3.5-9.5",
        "细胞角蛋白19片段", "0.46", "ng/mL", "0-3.3",
        "血脂（7项）", "第1页/共1页",
    ])
    assert [(f["label"], f["value"], f["unit"], f["reference"]) for f in fields] == [
        ("C反应蛋白", "1.2e-3", "mg/L", "0-10"),
        ("葡萄糖", "1.70", "mmol/L", "3.9-6.1"),
        ("糖类抗原125", "0.00", "U/mL", "0-35"),
        ("细胞角蛋白19片段", "0.46", "ng/mL", "0-3.3"),
    ]


def test_geometry_restores_reading_order_without_losing_repeated_values():
    page = {"overall_ocr_res": {
        "rec_texts": ["mmol/L", "葡萄糖", "5.0", "胃泌素-17", "5.0", "pmol/L"],
        "rec_boxes": [[200, 10, 260, 30], [10, 12, 90, 32], [120, 11, 160, 31],
                      [10, 60, 90, 80], [120, 62, 160, 82], [200, 61, 260, 81]],
    }}
    assert _extract_texts(page) == ["葡萄糖", "5.0", "mmol/L", "胃泌素-17", "5.0", "pmol/L"]
    fields = _extract_report_fields(_extract_texts(page))
    assert [field["value"] for field in fields] == ["5.0", "5.0"]


def test_repeated_cells_are_preserved():
    texts = _extract_texts({"overall_ocr_res": {"rec_texts": [
        "葡萄糖", "5.0", "mmol/L", "3.9-6.1", "葡萄糖", "5.0", "mmol/L", "3.9-6.1",
    ]}})
    assert len(texts) == 8
    assert len(_extract_report_fields(texts)) == 2


def test_inline_requires_result_separator():
    fields = _extract_report_fields(["胃泌素-17 1.70 1-15 pmol/L", "糖类抗原125：0.00 0-35 U/mL"])
    assert [(f["label"], f["value"]) for f in fields] == [("胃泌素-17", "1.70"), ("糖类抗原125", "0.00")]


def test_explicit_flag_marks_warning():
    for flag in ("↑", "高", "↓", "低"):
        fields = _extract_report_fields(["胃泌素-17", "16", "pmol/L", "1-15", flag])
        assert fields[0]["flag"] == flag
        assert fields[0]["status"] == "warning"
    fields = _extract_report_fields(["胃泌素-17 16 ↑ 1-15 pmol/L"])
    assert fields[0]["flag"] == "↑"


def test_title_and_missing_result_do_not_steal_next_row():
    fields = _extract_report_fields(["血脂（7项）", "0.00", "胃泌素-17", "pmol/L", "1-15",
                                     "糖类抗原125", "0.00", "U/mL", "0-35"])
    assert [f["label"] for f in fields] == ["糖类抗原125"]

def test_medicine_name_prefers_name_next_to_strength_over_first_noise():
    fields = _extract_medicine_fields([
        'bouaqol', 'Vnr 057965', 'gsk', 'Panadol', '500mg', 'paracetamol', '30',
    ])
    assert next(field['value'] for field in fields if field['label'] == '药品名称') == 'Panadol'
    assert any(field['label'] == '识别文本' for field in fields)


def test_medicine_name_on_same_line_as_strength():
    fields = _extract_medicine_fields(['生产企业：某厂', 'Panadol 500mg', '30'])
    assert next(field['value'] for field in fields if field['label'] == '药品名称') == 'Panadol'


def test_medicine_name_does_not_invent_from_brand_noise():
    fields = _extract_medicine_fields(['gsk', 'Vnr 057965', '500mg', '30'])
    assert not any(field['label'] == '药品名称' for field in fields)
    assert any(field['label'] == '识别文本' for field in fields)


def test_medicine_name_preserves_explicit_labels_and_chinese_forms():
    fields = _extract_medicine_fields(['药品名称：测试药', '另一药 500mg'])
    assert next(field['value'] for field in fields if field['label'] == '药品名称') == '测试药'
    fields = _extract_medicine_fields(['某厂家', '阿司匹林肠溶片'])
    assert next(field['value'] for field in fields if field['label'] == '药品名称') == '阿司匹林肠溶片'

def test_medicine_confirmation_rejects_missing_name_instead_of_using_noise():
    import pytest
    from app.schemas.models import OcrConfirmRequest
    from app.services.ocr.ocr_service import confirm_ocr_result

    payload = OcrConfirmRequest(confirmed=True, sourceType='medicine',
                                fields=[{'label': '识别文本', 'value': 'gsk 500mg'}],
                                texts=['gsk', '500mg'])
    with pytest.raises(ValueError, match='填写药品名称'):
        confirm_ocr_result(payload, owner_id='test-owner')


def test_medicine_strength_next_to_name_prefills_specification_only():
    fields = _extract_medicine_fields(['bouaqol', 'gsk', 'Panadol', '500mg', 'paracetamol', '30'])
    assert next(f['value'] for f in fields if f['label'] == '药品名称') == 'Panadol'
    assert next(f['value'] for f in fields if f['label'] == '规格') == '500mg'
    assert not any(f['label'] == '用法用量' for f in fields)


def test_medicine_strength_does_not_come_from_unrelated_number():
    fields = _extract_medicine_fields(['Panadol', 'paracetamol', '30', '500mg'])
    assert not any(f['label'] == '规格' for f in fields)


def test_ocr_job_result_is_scoped_to_creating_user(monkeypatch, member_api_db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import ocr
    from app.schemas.models import UserProfile
    from app.db import session as db_session
    from app.db.models import OcrJobORM
    from app.services.ocr import ocr_service
    from app.services.auth.auth_service import get_current_user

    app = FastAPI()
    app.include_router(ocr.router, prefix='/api')
    owner = {'id': 'owner-a'}
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id=owner['id'])
    from app.db.member_scope import self_member_id
    with db_session.SessionLocal.begin() as session:
        session.add(OcrJobORM(id="job-a", owner_id="owner-a", member_id=self_member_id("owner-a"),
                              source_type="medicine", image_filename="asset", original_filename="box.png",
                              status="succeeded", created_at=ocr_service._db_now(session), completed_at=ocr_service._db_now(session),
                              lease_token="", attempts=1, result_json='{"texts":["private"]}', error=""))
    client = TestClient(app)
    assert client.get('/api/ocr/jobs/job-a').status_code == 200
    owner['id'] = 'owner-b'
    assert client.get('/api/ocr/jobs/job-a').status_code == 404
    assert client.get('/api/ocr/jobs/job-unknown').status_code == 404


def test_ocr_submission_requires_authenticated_owner(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import ocr
    app = FastAPI()
    app.include_router(ocr.router, prefix='/api')
    response = TestClient(app).post('/api/ocr/medicines/scan', files={'file': ('box.png', b'image', 'image/png')})
    assert response.status_code == 401
