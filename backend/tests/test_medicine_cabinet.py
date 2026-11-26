from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import medicines
from app.db import session as db_session
from app.db.models import DrugLeafletORM, DrugLeafletSectionORM
from app.repositories.health_repository import HealthRepository, seed_defaults
from app.schemas.models import LeafletDraftRequest, LeafletImportRequest, Medicine, MedicineWrite
from app.services.platform import data_store
from app.services.leaflets import leaflet_service
from app.services.ai import rag_service
from app.services.medicines import medicine_management
from app.services.auth.auth_service import get_current_user
from app.schemas.models import UserProfile
from app.services.health.health_workflows import inspect_cabinet


@pytest.fixture
def database(monkeypatch):
    path = Path(__file__).parent / f"cabinet-{uuid4().hex}.db"
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(data_store, "SessionLocal", factory)
    monkeypatch.setattr(leaflet_service, "SessionLocal", factory)
    monkeypatch.setattr(medicine_management, "SessionLocal", factory)
    db_session.init_db()
    yield engine, factory
    engine.dispose()
    path.unlink(missing_ok=True)


@pytest.fixture
def client(database):
    app = FastAPI()
    app.include_router(medicines.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id="owner")
    with TestClient(app) as client:
        yield client


def test_legacy_migration_preserves_records_and_is_idempotent(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool)
    monkeypatch.setattr(db_session, "engine", engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE medicines (id VARCHAR(64) PRIMARY KEY, name VARCHAR(128), stock INTEGER)"))
        conn.execute(text("INSERT INTO medicines VALUES ('old', '旧药品', 80)"))
    db_session.init_db()
    db_session.init_db()
    with engine.connect() as conn:
        row = conn.execute(text("SELECT stock, stock_unit, stock_verified FROM medicines WHERE id='old'")).one()
        assert tuple(row) == (80, "", 0)
    engine.dispose()


def test_no_demo_medicines_are_seeded(database):
    _, factory = database
    with factory() as session:
        seed_defaults(session)
        assert HealthRepository(session).list_medicines() == []
        HealthRepository(session).create_medicine(MedicineWrite(id="existing", name="已有药品"))
        seed_defaults(session)
        assert [m.id for m in HealthRepository(session).list_medicines()] == ["existing"]


@pytest.mark.parametrize("change", [
    {"name": "  "}, {"stock": -1}, {"stock": 1.5}, {"stock": True},
    {"stock": "1"}, {"expire": "2026-02-30"}, {"expire": "20260101"},
    {"expire": "2026-1-01"}, {"expire": "2026-01-01T00:00:00"},
])
def test_invalid_write_rejected(client, change):
    assert client.post("/api/medicines", json={"name": "药品", **change}).status_code == 422
    assert client.put("/api/medicines/any", json={"name": "药品", **change}).status_code == 422


def test_detail_update_and_restock_contract(client):
    created = client.post("/api/medicines", json={"name": " 药品 ", "stock": 2, "stock_unit": " 片 ", "stock_verified": True}).json()
    mid = created["id"]
    assert created["name"] == "药品" and created["stock_unit"] == "片"
    assert client.get(f"/api/medicines/{mid}").json() == created
    assert client.post(f"/api/medicines/{mid}/restock", json={"quantity": 3, "request_id":"restock-3"}).json()["stock"] == 5
    for quantity in (0, -1, 1.5, True, "2"):
        assert client.post(f"/api/medicines/{mid}/restock", json={"quantity": quantity, "request_id":"invalid"}).status_code == 422
    assert client.get("/api/medicines/missing").status_code == 404
    assert client.post("/api/medicines/missing/restock", json={"quantity": 1, "request_id":"one"}).status_code == 404
    for fields in ({}, {"stock_verified": True}, {"stock_unit": "片"}):
        response = client.put(f"/api/medicines/{mid}", json={"name": "更新药品", **fields})
        assert response.status_code == 200
        assert client.post(f"/api/medicines/{mid}/restock", json={"quantity": 1, "request_id":"one"}).status_code == 409


def test_atomic_concurrent_restock(database):
    _, factory = database
    with factory() as session:
        HealthRepository(session).create_medicine(MedicineWrite(id="atomic", name="药品", stock=1, stock_unit="片", stock_verified=True))
    def restock(_):
        with factory() as session:
            return HealthRepository(session).restock_medicine("atomic", 2).stock
    with ThreadPoolExecutor(max_workers=6) as pool:
        stocks = list(pool.map(restock, range(20)))
    assert sorted(stocks) == list(range(3, 42, 2))
    with factory() as session:
        assert HealthRepository(session).get_medicine("atomic").stock == 41


def test_inspection_handles_unverified_and_legacy_invalid_expiry():
    for verified, unit in ((False, "片"), (True, ""), (False, "")):
        result = inspect_cabinet([Medicine(id="legacy", name="药品", stock=0, stock_verified=verified, stock_unit=unit, expire="20260101")], date(2026, 1, 1), 3, 30)
        codes = {item["code"] for item in result["findings"]}
        assert "stock_unverified" in codes and "low_stock" not in codes
        assert "unknown_expiry" in codes
        assert all(item["id"] == item["medicine_id"] == "legacy" for item in result["findings"])
    for expire, code in (("", "unknown_expiry"), ("2025-12-31", "expired"), ("2026-01-01", "expiring"), ("2026-01-31", "expiring")):
        result = inspect_cabinet([Medicine(name="药品", expire=expire)], date(2026, 1, 1), 3, 30)
        assert code in {item["code"] for item in result["findings"]}


def test_search_and_list_only_approved_leaflets(client, database, monkeypatch):
    _, factory = database
    with factory() as session:
        for status in ("approved", "pending_review", "rejected"):
            session.add(DrugLeafletORM(id=status, generic_name="测试药品", status=status, source_url=f"https://example.com/{status}", raw_file_path="", content_hash=f"leaflet-{status}"))
            session.flush()
            session.add(DrugLeafletSectionORM(id=f"section-{status}", leaflet_id=status, section_name="作用功效", content=f"测试药品相关内容 {status}", section_order=0, content_hash=f"section-{status}"))
        session.commit()
    def forbidden(*args, **kwargs):
        raise AssertionError("Search must not access personal/global corpus or generate advice")
    monkeypatch.setattr(rag_service, "build_corpus", forbidden)
    monkeypatch.setattr(rag_service, "get_knowledge_documents", forbidden)
    monkeypatch.setattr(data_store, "get_profile", forbidden)
    monkeypatch.setattr(data_store, "list_medicines", forbidden)
    response = client.get("/api/medicines/search", params={"q": "测试药品"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["results"] == [{"id": "section-approved", "name": "测试药品", "content": "测试药品相关内容 approved", "source_url": "https://example.com/approved", "status": "approved", "section_name": "作用功效"}]
    assert [item.id for item in leaflet_service.list_leaflets()] == ["approved"]
    assert client.get("/api/medicines/search?q=完全不相关").json()["status"] == "empty"
    assert client.get("/api/medicines/search?q=%20").json()["results"] == []
    monkeypatch.setattr(leaflet_service, "approved_chunks", lambda: (_ for _ in ()).throw(RuntimeError("database unavailable")))
    assert client.get("/api/medicines/search?q=测试药品").json() == {"status": "unavailable", "results": [], "message": "说明书检索暂不可用，请稍后重试"}


def batch(client, **changes):
    payload = dict(name="同一药品", manufacturer="厂家", specification="10mg", approval_number="国药准字H1", stock=5, stock_unit="片", stock_verified=True, expire="2099-01-01")
    response = client.post("/api/medicines", json=payload | changes)
    assert response.status_code == 201, response.text
    return response.json()


def movement(client, mid, kind, quantity, key, **extra):
    return client.post(f"/api/medicines/{mid}/movements", json=dict(kind=kind, quantity=quantity, request_id=key, **extra))


def test_owner_scope_and_no_unowned_exposure(client, database):
    mine = batch(client)
    app = client.app
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id="other")
    assert client.get("/api/medicines").json() == []
    for path in (mine['id'], mine['id']+'/batches', mine['id']+'/movements', mine['id']+'/leaflets'):
        assert client.get('/api/medicines/'+path).status_code == 404
    assert movement(client, mine['id'], 'consume', 1, 'x').status_code == 404
    assert client.get('/api/medicines/legacy').status_code == 403
    assert client.post(f"/api/medicines/{mine['id']}/claim").status_code == 403
    app.dependency_overrides.clear()
    assert client.get('/api/medicines').status_code == 401


def test_fefo_identity_expiry_unverified_explicit_and_rollback(client):
    later = batch(client, expire="2099-02-01")
    early = batch(client)
    expired = batch(client, expire="2000-01-01", stock=99)
    unverified = batch(client, stock_verified=False, stock=99)
    assert early['group_id'] == later['group_id']
    assert movement(client, later['id'], 'consume', 7, 'fefo').status_code == 200
    assert client.get('/api/medicines/'+early['id']).json()['stock'] == 0
    assert client.get('/api/medicines/'+later['id']).json()['stock'] == 3
    assert movement(client, later['id'], 'consume', 7, 'fefo').status_code == 200
    assert movement(client, later['id'], 'consume', 8, 'fefo').status_code == 409
    assert movement(client, later['id'], 'consume', 4, 'not-enough').status_code == 409
    assert movement(client, later['id'], 'consume', 1, 'expired', batch_id=expired['id']).status_code == 409
    assert movement(client, later['id'], 'consume', 1, 'unverified', batch_id=unverified['id']).status_code == 409
    assert client.get('/api/medicines/'+later['id']).json()['stock'] == 3
    missing_a = batch(client, manufacturer="")
    missing_b = batch(client, manufacturer="")
    assert missing_a['group_id'] != missing_b['group_id']


def test_ledger_undo_discard_stocktake_and_stale_protection(client):
    med = batch(client)
    mid = med['id']
    first = movement(client, mid, 'discard', 2, 'discard').json()
    undone = client.post('/api/medicines/movements/'+first['id']+'/undo', json={'request_id':'undo'})
    assert undone.status_code == 200
    assert client.post('/api/medicines/movements/'+first['id']+'/undo', json={'request_id':'undo'}).json()['id'] == undone.json()['id']
    assert client.post('/api/medicines/movements/'+first['id']+'/undo', json={'request_id':'undo2'}).status_code == 409
    assert client.get('/api/medicines/'+mid).json()['stock'] == 5
    newer = movement(client, mid, 'stocktake', 10, 'count').json()
    movement(client, mid, 'restock', 1, 'restock')
    assert client.post('/api/medicines/movements/'+newer['id']+'/undo', json={'request_id':'stale'}).status_code == 409
    assert client.get('/api/medicines/'+mid).json()['stock'] == 11
    before = len(client.get('/api/medicines/'+mid+'/movements').json())
    changed = client.get('/api/medicines/'+mid).json() | {'stock':12}
    assert client.put('/api/medicines/'+mid, json=changed).status_code == 200
    assert len(client.get('/api/medicines/'+mid+'/movements').json()) == before+1


def test_manual_plans_checkin_once_no_auto_deductions(client):
    from datetime import timedelta
    med = batch(client)
    today_date = medicine_management.cabinet_today()
    day = today_date.isoformat()
    plan_payload = dict(times=['00:01', '23:59'], quantity=2, start_date=day)
    plan = client.post('/api/medicines/'+med['id']+'/plans', json=plan_payload).json()
    today = client.get('/api/medicines/manage/overview').json()
    assert len(today['tasks']) == 2 and all(t['status']=='pending' for t in today['tasks'])
    assert today['adherence']['taken'] == 0
    payload = dict(date=day, time='00:01', request_id='check')
    path = '/api/medicines/plans/'+plan['id']+'/check-in'
    assert client.post(path, json=payload).status_code == 200
    assert client.post(path, json=payload | {'request_id':'another-key'}).status_code == 200
    assert client.get('/api/medicines/'+med['id']).json()['stock'] == 3
    assert client.get('/api/medicines/today').json()['adherence'] == dict(taken=1,total=2,missed=0,rate=0.5)
    assert client.post(path, json=payload | {'date':(today_date-timedelta(days=1)).isoformat()}).status_code == 409
    client.delete('/api/medicines/plans/'+plan['id'])
    assert client.post(path,json=payload | {'time':'23:59','request_id':'inactive'}).status_code == 409
    assert client.get('/api/medicines/'+med['id']).json()['stock'] == 3
    assert client.get('/api/medicines/today').json()['adherence']['taken'] == 1


def test_concurrent_consumption_idempotent(database):
    from app.schemas.models import MedicineMovementRequest
    med = medicine_management.create_medicine('owner', MedicineWrite(name='药品', stock=50, stock_unit='片', stock_verified=True, expire='2099-01-01'))
    payload = MedicineMovementRequest(kind='consume', quantity=3, request_id='same')
    with ThreadPoolExecutor(max_workers=6) as pool:
        records = list(pool.map(lambda _: medicine_management.move('owner', med.id, payload), range(12)))
    assert len({r['id'] for r in records}) == 1
    assert medicine_management.get_medicine('owner',med.id).stock == 47


def test_exact_leaflet_conflict_partial_missing(client, database, monkeypatch):
    import app.db.session as session_module
    _, factory = database
    monkeypatch.setattr(session_module, 'SessionLocal', factory)
    med = batch(client)
    with factory() as session:
        for mid, manufacturer, status in [('exact','厂家','approved'),('conflict','他厂','approved'),('partial','','approved'),('pending','厂家','pending_review')]:
            session.add(DrugLeafletORM(id=mid,generic_name=med['name'],manufacturer=manufacturer,specification=med['specification'],approval_number=med['approval_number'],source_url='https://example.com/'+mid,raw_file_path='',content_hash=mid,status=status))
        session.commit()
    result = client.get('/api/medicines/'+med['id']+'/leaflets').json()
    assert result['status'] == 'exact' and result['authoritative']
    assert {r['id']:r['match_status'] for r in result['results']} == {'exact':'exact','conflict':'conflict','partial':'partial'}
    unrelated = batch(client,name='其他名称',approval_number='other')
    assert client.get('/api/medicines/'+unrelated['id']+'/leaflets').json()['status'] == 'missing'


def test_manual_leaflet_draft_is_pending_and_idempotent(database, monkeypatch, tmp_path):
    _, factory = database
    monkeypatch.setattr(leaflet_service, 'SessionLocal', factory)
    monkeypatch.setattr(leaflet_service.settings, 'leaflet_output_dir', str(tmp_path))
    payload = LeafletDraftRequest(
        generic_name='测试药',
        manufacturer='测试厂家',
        sections={'作用功效': '用户填写的作用功效', '禁忌': '用户填写的禁忌'},
    )

    first = leaflet_service.create_leaflet_draft(payload, owner='owner')
    second = leaflet_service.create_leaflet_draft(payload, owner='owner')
    other_medicine = leaflet_service.create_leaflet_draft(
        LeafletDraftRequest(generic_name='另一种药', sections=payload.sections), owner='owner'
    )

    assert first.id == second.id
    assert other_medicine.id != first.id
    assert first.status == 'pending_review'
    assert first.source_type == 'user_submitted'
    assert {section.section_name: section.content for section in first.sections} == {
        '作用功效': '用户填写的作用功效', '禁忌': '用户填写的禁忌'
    }
    assert leaflet_service.list_leaflets() == []


def test_baike_leaflet_import_keeps_user_edited_sections_pending(database, monkeypatch, tmp_path):
    from types import SimpleNamespace

    _, factory = database
    monkeypatch.setattr(leaflet_service, 'SessionLocal', factory)
    monkeypatch.setattr(leaflet_service.settings, 'leaflet_output_dir', str(tmp_path))
    monkeypatch.setattr(
        leaflet_service.candidate_store,
        'resolve',
        lambda *args: SimpleNamespace(
            status='ok',
            html=b'<html>source</html>',
            final_url='https://baike.baidu.com/item/test',
            text='测试药\n作用功效\n原始功效\n用法用量\n每日一次\n禁忌\n原始禁忌',
        ),
    )
    result = leaflet_service.import_baike_leaflet(
        LeafletImportRequest(
            generic_name='测试药',
            candidate_id='candidate',
            content_hash='source-hash',
            confirmed=True,
            sections={'作用功效': '用户修订功效', '用法用量': '', '禁忌': '用户补充禁忌'},
        ),
        owner='owner',
    )

    assert result.status == 'pending_review'
    assert {section.section_name: section.content for section in result.sections} == {
        '作用功效': '用户修订功效', '禁忌': '用户补充禁忌'
    }
