import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from app.services.ocr.ocr_process import ResidentOcrWorker


FAKE_WORKER = '''
import json, os, sys, time
requests = 0
for line in sys.stdin:
    payload = json.loads(line)
    requests += 1
    action = payload['config'].get('action', 'ok')
    if action == 'sleep':
        time.sleep(5)
    if action == 'exit':
        sys.exit(7)
    if action == 'malformed':
        print('not-json', flush=True)
        continue
    if action == 'flood':
        os.write(2, b'diagnostic' * 200000)
    if action == 'oversized':
        print('x' * 2048, flush=True)
        continue
    result = {'id': payload['id'], 'raw': [{'image': payload['image_path']}],
              'worker': {'pid': os.getpid(), 'requests': requests, 'engineLoads': 1}}
    if action == 'wrong-id':
        result['id'] = 'incorrect'
    if action == 'error':
        result['error'] = 'Fixture engine failure'
    print(json.dumps(result), flush=True)
'''


@pytest.fixture
def worker(tmp_path):
    script = tmp_path / 'worker.py'
    script.write_text(FAKE_WORKER)
    instance = ResidentOcrWorker(sys.executable, 'medicine', script)
    try:
        yield instance
    finally:
        instance.close()


def test_consecutive_images_reuse_worker_without_mixing_results(worker, tmp_path):
    first = worker.execute(tmp_path / 'a.jpg', tmp_path / 'a', {}, 5)
    second = worker.execute(tmp_path / 'b.jpg', tmp_path / 'b', {}, 5)
    assert first['worker']['pid'] == second['worker']['pid']
    assert [first['worker']['requests'], second['worker']['requests']] == [1, 2]
    assert first['raw'][0]['image'] != second['raw'][0]['image']
    assert second['raw'][0]['image'] == str((tmp_path / 'b.jpg').resolve())


def test_concurrent_callers_are_serialized(worker, tmp_path):
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(worker.execute, tmp_path / f'{i}.jpg', tmp_path / str(i), {}, 5)
                   for i in range(3)]
        results = [future.result() for future in futures]
    assert len({result['worker']['pid'] for result in results}) == 1
    assert sorted(result['worker']['requests'] for result in results) == [1, 2, 3]
    assert [result['raw'][0]['image'] for result in results] == [str((tmp_path / f'{i}.jpg').resolve()) for i in range(3)]


@pytest.mark.parametrize('action', ['exit', 'malformed', 'wrong-id', 'error'])
def test_broken_workers_are_reaped_and_next_request_recovers(worker, tmp_path, action):
    with pytest.raises(RuntimeError):
        worker.execute(tmp_path / 'a.jpg', tmp_path / 'a', {'action': action}, 5)
    assert worker._process is None
    recovered = worker.execute(tmp_path / 'b.jpg', tmp_path / 'b', {}, 5)
    assert recovered['worker']['requests'] == 1


def test_timeout_reaps_worker_without_returning_late_results(worker, tmp_path):
    with pytest.raises(subprocess.TimeoutExpired):
        worker.execute(tmp_path / 'a.jpg', tmp_path / 'a', {'action': 'sleep'}, .1)
    assert worker._process is None
    assert worker.execute(tmp_path / 'b.jpg', tmp_path / 'b', {}, 5)['worker']['requests'] == 1


def test_configuration_change_restarts_worker(worker, tmp_path):
    first = worker.execute(tmp_path / 'a.jpg', tmp_path / 'a', {}, 5)
    previous = worker._process
    second = worker.execute(tmp_path / 'b.jpg', tmp_path / 'b', {'orientation': True}, 5)
    assert first['worker']['pid'] != second['worker']['pid']
    assert previous.poll() is not None


def test_diagnostic_output_cannot_block_protocol(worker, tmp_path):
    result = worker.execute(tmp_path / 'a.jpg', tmp_path / 'a', {'action': 'flood'}, 5)
    assert result['worker']['requests'] == 1


def test_response_size_limit_reaps_process(worker, tmp_path, monkeypatch):
    from app.services.ocr import ocr_process

    monkeypatch.setattr(ocr_process, 'MAX_RESPONSE_BYTES', 1024)
    with pytest.raises(RuntimeError, match='size limit'):
        worker.execute(tmp_path / 'a.jpg', tmp_path / 'a', {'action': 'oversized'}, 5)
    assert worker._process is None


def test_shutdown_reaps_worker_and_rejects_further_work(worker, tmp_path):
    worker.execute(tmp_path / 'a.jpg', tmp_path / 'a', {}, 5)
    previous = worker._process
    worker.close()
    assert previous.poll() is not None
    with pytest.raises(RuntimeError, match='shutting down'):
        worker.execute(tmp_path / 'b.jpg', tmp_path / 'b', {}, 5)


def test_shutdown_interrupts_inflight_request_without_leaving_process(worker, tmp_path):
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(worker.execute, tmp_path / 'a.jpg', tmp_path / 'a', {'action': 'sleep'}, 30)
        for _ in range(100):
            if worker._process is not None:
                break
            time.sleep(.01)
        previous = worker._process
        assert previous is not None
        worker.close()
        with pytest.raises(RuntimeError):
            future.result(timeout=5)
        assert previous.poll() is not None


@pytest.mark.parametrize('kind', ['medicine', 'report'])
def test_model_constructor_only_runs_once_per_worker(monkeypatch, kind):
    from app.services.ocr.ocr_worker import OcrEngine
    from app.services.ocr import ocr_worker

    calls = []
    predictor = object()
    def model(**options):
        calls.append(options)
        return predictor
    monkeypatch.setitem(sys.modules, 'paddleocr', SimpleNamespace(PaddleOCR=model, PPStructureV3=model))
    monkeypatch.setattr(ocr_worker, 'report_model_options', lambda config: {
        'text_detection_model_dir': 'fixture-report-models',
    })
    engine = OcrEngine(kind, {'use_orientation': True, 'crop_model': 'off',
                              'use_tables': True, 'use_unwarping': True})
    engine._load()
    engine._load()
    assert engine.engine is predictor
    assert len(calls) == 1
    assert engine.loads == 1
    assert calls[0]['use_doc_orientation_classify'] is True
    if kind == 'medicine':
        assert calls[0]['use_doc_unwarping'] is False
        assert calls[0]['use_textline_orientation'] is False
        assert calls[0]['text_detection_model_name'] == 'PP-OCRv5_mobile_det'
    else:
        assert calls[0]['use_doc_unwarping'] is True
        assert calls[0]['text_detection_model_dir'] == 'fixture-report-models'


def test_medicine_crop_module_loads_after_domain_move(monkeypatch):
    from app.services.ocr.ocr_worker import OcrEngine
    from pathlib import Path

    monkeypatch.setitem(sys.modules, 'paddleocr', SimpleNamespace(PaddleOCR=lambda **kwargs: object()))
    engine = OcrEngine('medicine', {'use_orientation': False, 'crop_model': 'mobile'})
    engine._load()
    assert engine.crop_module.plan_regions({'overall_ocr_res': {}}) == []
    assert Path(engine.crop_module.__file__).parent.name == 'medicines'


def test_report_wrapper_preserves_engine_options(monkeypatch, tmp_path):
    from app.services.ocr import ocr_service

    calls = []
    def run(*args):
        calls.append(args)
        return {'raw': [], 'output_dir': str(args[3])}
    monkeypatch.setattr(ocr_service, 'run_resident_ocr', run)
    ocr_service._run_ppstructure(tmp_path / 'report.jpg')
    _, kind, _, output, config, timeout = calls[0]
    assert kind == 'report'
    assert config['use_tables'] is True
    assert config['use_orientation'] == ocr_service.settings.ocr_use_orientation
    assert config['use_unwarping'] == ocr_service.settings.ocr_use_unwarping
    assert timeout == ocr_service.settings.ocr_timeout_seconds
    assert output.name == 'report_structure'


def test_shutdown_prevents_queued_jobs_from_spawning_new_workers(tmp_path):
    from app.services.ocr import ocr_process

    ocr_process.shutdown_ocr_workers()
    try:
        with pytest.raises(RuntimeError, match='shutting down'):
            ocr_process.run_resident_ocr(sys.executable, 'medicine',
                                         tmp_path / 'a.jpg', tmp_path / 'a', {}, 5)
        assert not ocr_process._WORKERS
    finally:
        ocr_process.start_ocr_workers()


def test_missing_interpreter_fails_without_leaving_a_worker(tmp_path):
    worker = ResidentOcrWorker(str(tmp_path / 'missing-python'), 'medicine')
    try:
        with pytest.raises(FileNotFoundError):
            worker.execute(tmp_path / 'a.jpg', tmp_path / 'a', {}, 5)
        assert worker._process is None
    finally:
        worker.close()


def test_application_lifespan_closes_ocr_workers_on_failure(monkeypatch):
    import asyncio
    from app import main

    events = []
    monkeypatch.setattr(main, 'start_ocr_workers', lambda: events.append('start'))
    monkeypatch.setattr(main, 'start_scan_job_worker', lambda: events.append('queue-start'))
    monkeypatch.setattr(main, 'shutdown_scan_job_worker', lambda: events.append('shutdown'))
    monkeypatch.setattr(main._BAIKE_BROWSER, 'close', lambda: events.append('browser-close'))

    async def run():
        with pytest.raises(RuntimeError, match='fixture failure'):
            async with main.lifespan(main.app):
                raise RuntimeError('fixture failure')

    asyncio.run(run())
    assert events == ['start', 'queue-start', 'shutdown', 'browser-close']


def test_report_json_view_excludes_images_and_preserves_table_geometry():
    from app.services.ocr.ocr_worker import prediction_data

    table = {'cell_box_list': [[0, 0, 20, 10]], 'pred_html': '<table></table>',
             'table_ocr_pred': {'rec_texts': ['Fixture'], 'rec_polys': [[[0, 0], [20, 0], [20, 10], [0, 10]]]}}
    class Result(dict):
        @property
        def json(self):
            return {'res': {'table_res_list': [table],
                            'overall_ocr_res': {'rec_texts': ['Fixture']},
                            'doc_preprocessor_res': {'angle': 90}}}
    data = prediction_data(Result(input_img=object(), output_img=object()))
    assert 'input_img' not in data and 'output_img' not in data
    assert data['table_res_list'][0] == table
    assert data['doc_preprocessor_res']['angle'] == 90


def test_report_export_keeps_html_but_skips_unused_visual_and_xlsx_artifacts(tmp_path):
    from app.services.ocr.ocr_worker import export_report

    calls = []
    prediction = SimpleNamespace(
        save_to_html=lambda path: calls.append(('html', path)),
        save_to_img=lambda path: calls.append(('image', path)),
        save_to_xlsx=lambda path: calls.append(('xlsx', path)),
    )
    export_report(prediction, tmp_path, save_debug=False)
    assert [name for name, _ in calls] == ['html']
    calls.clear()
    export_report(prediction, tmp_path, save_debug=True)
    assert [name for name, _ in calls] == ['html', 'image', 'xlsx']
