import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.error import URLError

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.notifications import router
from app.core.config import settings
from app.db.models import UserORM
from app.db import session as database
from app.db.notification_models import NotificationOutboxORM, SubscriptionBudgetORM
from app.db.session import Base
from app.schemas.models import AuthLoginRequest
from app.services.auth import auth_service
from app.services.notifications import notification_service as service

OPENID = 'o' + 'A' * 27
NOW = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setattr(service, 'SessionLocal', factory)
    monkeypatch.setattr(settings, 'notifications_enabled', True)
    monkeypatch.setattr(settings, 'wechat_app_id', 'test-app')
    monkeypatch.setattr(settings, 'wechat_app_secret', 'test-secret')
    monkeypatch.setattr(settings, 'notification_templates', json.dumps({'dose': 'template', 'low_stock': 'inventory'}))
    monkeypatch.setattr(settings, 'notification_field_mapping', json.dumps({
        'dose': {'thing1': 'title', 'time2': 'time'}, 'low_stock': {'thing1': 'message'}}))
    monkeypatch.setattr(service, '_token', {'value': '', 'expires': 0.0})
    with factory() as session:
        session.add(UserORM(id='owner', openid=OPENID, nickname='test', avatar_url=''))
        session.commit()
    yield factory
    engine.dispose()


def item(**extra):
    return {'owner_id': 'owner', 'kind': 'dose', 'entity_id': 'plan:today:10:00',
            'due_at': NOW, 'name': 'PRIVATE medicine', 'quantity': 1, 'unit': 'tablet', **extra}


def consent(request='request', template='template'):
    return service.record_subscription('owner', OPENID, request, template, True)


def fake_http(path, params, payload=None):
    if path == 'cgi-bin/token':
        return {'access_token': 'token', 'expires_in': 7200}
    return {'errcode': 0}


def test_consent_is_single_budget_and_duplicate_idempotent(db):
    consent()
    consent()
    assert service.subscription_status('owner', OPENID)['budgets'] == {'template': 1}
    with pytest.raises(HTTPException) as exc:
        service.record_subscription('owner', OPENID, 'request', 'template', False)
    assert exc.value.status_code == 409
    service.record_subscription('owner', OPENID, 'denied', 'template', False)
    assert service.subscription_status('owner', OPENID)['budgets']['template'] == 1


def test_outbox_dedup_private_payload_acceptance_not_delivery(db):
    consent()
    with patch.object(service, 'due_items', return_value=[item(), item()]), patch.object(service, 'wechat_json', side_effect=fake_http) as http:
        service.run_once(NOW)
        service.run_once(NOW + timedelta(seconds=60))
    sends = [call for call in http.call_args_list if call.args[0].endswith('/send')]
    assert len(sends) == 1
    assert 'PRIVATE' not in json.dumps(sends[0].args[2])
    assert service.history('owner')[0]['status'] == 'accepted'
    assert service.history('other') == []
    assert service.subscription_status('owner', OPENID)['budgets']['template'] == 0


def test_no_consent_no_send(db):
    with patch.object(service, 'due_items', return_value=[item()]), patch.object(service, 'wechat_json', side_effect=fake_http) as http:
        service.run_once(NOW)
    assert all(not c.args[0].endswith('/send') for c in http.call_args_list)
    assert service.history('owner')[0]['error_code'] == 'consent_required'


def test_unknown_outcome_never_retried(db):
    consent()
    def timeout(path, params, payload=None):
        if payload is not None:
            raise URLError('timeout')
        return fake_http(path, params, payload)
    with patch.object(service, 'due_items', return_value=[item()]), patch.object(service, 'wechat_json', side_effect=timeout) as http:
        service.run_once(NOW)
        service.run_once(NOW + timedelta(hours=1))
    assert len([c for c in http.call_args_list if c.args[0].endswith('/send')]) == 1
    assert service.history('owner')[0]['status'] == 'unknown'


def test_explicit_rejection_safe_bounded_retry_no_extra_budget(db):
    consent()
    responses = iter([{'access_token': 'token'}, {'errcode': 42001}, {'access_token': 'new-token'}, {'errcode': 0}])
    with patch.object(service, 'due_items', return_value=[item()]), patch.object(service, 'wechat_json', side_effect=lambda *args: next(responses)):
        service.run_once(NOW)
        service.run_once(NOW + timedelta(minutes=3))
    assert service.history('owner')[0]['status'] == 'accepted'
    assert service.history('owner')[0]['attempts'] == 2
    assert service.subscription_status('owner', OPENID)['budgets']['template'] == 0


def test_cancelled_source_not_dispatched(db):
    consent()
    with patch.object(service, 'due_items', side_effect=[[item()], []]), patch.object(service, 'wechat_json') as http:
        service.run_once(NOW)
    http.assert_not_called()
    assert service.history('owner')[0]['status'] == 'cancelled'
    assert service.subscription_status('owner', OPENID)['budgets']['template'] == 1


def test_daily_inventory_dedup_and_no_budget_overspend(db):
    consent(template='inventory')
    inventory = item(kind='low_stock', entity_id='group')
    with patch.object(service, 'due_items', return_value=[inventory]), patch.object(service, 'wechat_json', side_effect=fake_http) as http:
        service.run_once(NOW)
        inventory['due_at'] = NOW + timedelta(minutes=1)
        service.run_once(NOW + timedelta(minutes=2))
    assert len(service.history('owner')) == 1
    assert len([c for c in http.call_args_list if c.args[0].endswith('/send')]) == 1


def test_settings_and_dev_openids_fail_closed(db, monkeypatch):
    assert not service.availability('local_123')['enabled']
    monkeypatch.setattr(settings, 'notifications_enabled', False)
    with patch.object(service, 'due_items') as source:
        assert service.run_once(NOW) == 0
    source.assert_not_called()
    with pytest.raises(HTTPException):
        consent()
    monkeypatch.setattr(settings, 'notifications_enabled', True)
    monkeypatch.setattr(settings, 'wechat_app_id', '')
    monkeypatch.setattr(settings, 'wechat_app_secret', '')
    monkeypatch.setattr(settings, 'notification_templates', '{}')
    monkeypatch.setattr(settings, 'notification_field_mapping', '{}')
    state = service.availability(OPENID)
    assert state['reason'] == 'configuration_missing'
    assert state['configuration_errors'] == [
        'WECHAT_APP_ID', 'WECHAT_APP_SECRET',
        'NOTIFICATION_TEMPLATES (valid non-empty JSON mapping)',
    ]
    monkeypatch.setattr(settings, 'notification_field_mapping', '{}')
    assert service.availability(OPENID)['reason'] == 'configuration_missing'


def test_disabled_notifications_hide_configuration_diagnostics(db, monkeypatch):
    monkeypatch.setattr(settings, 'notifications_enabled', False)
    state = service.availability(OPENID)
    assert state['reason'] == 'disabled'
    assert state['configuration_errors'] == []


def test_api_rejects_unauthenticated_and_owner_isolation(db):
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    assert client.get('/notifications/status').status_code == 401
    assert client.post('/notifications/subscriptions', json={
        'request_id': 'r', 'template_id': 'template', 'accepted': True}).status_code == 401
    token = auth_service._issue_token('owner')
    headers = {'Authorization': f'Bearer {token}'}
    assert client.get('/notifications/status', headers=headers).json()['enabled']
    assert client.post('/notifications/subscriptions', headers=headers, json={
        'request_id': 'r', 'template_id': 'template', 'accepted': 'true'}).status_code == 422


def test_real_login_exchange_and_production_fail_closed(db, monkeypatch):
    monkeypatch.setattr(settings, 'app_env', 'production')
    with patch.object(service, 'wechat_json', return_value={'openid': OPENID, 'session_key': 'never persisted'}) as http:
        result = auth_service.login_with_wechat(AuthLoginRequest(code='code'))
    assert result.user.openid == OPENID
    assert http.call_args.args[0] == 'sns/jscode2session'
    monkeypatch.setattr(settings, 'wechat_app_id', '')
    monkeypatch.setattr(settings, 'wechat_app_secret', '')
    with pytest.raises(HTTPException) as exc:
        auth_service.login_with_wechat(AuthLoginRequest(code='code'))
    assert exc.value.status_code == 503


def test_http_uses_official_host_timeout_and_json(db):
    with patch.object(service.request, 'urlopen') as http:
        http.return_value.__enter__.return_value.read.return_value = b'{"errcode":0}'
        assert service.wechat_json('cgi-bin/message/subscribe/send', {'access_token': 'token'}, {'data': {}}) == {'errcode': 0}
    assert http.call_args.args[0].full_url.startswith('https://api.weixin.qq.com/')
    assert http.call_args.kwargs['timeout'] == settings.notification_http_timeout_seconds


def test_crash_after_send_intent_is_unknown_not_replayed(db):
    with db() as session:
        session.add(NotificationOutboxORM(id='crashed', owner_id='owner', template_id='template', kind='dose', entity_id='plan',
            due_at=NOW, status='sending', attempts=1, budget_reserved=True,
            next_attempt_at=NOW, updated_at=NOW - timedelta(minutes=5)))
        session.commit()
    with patch.object(service, 'due_items', return_value=[]), patch.object(service, 'wechat_json') as http:
        service.run_once(NOW)
    http.assert_not_called()
    assert service.history('owner')[0]['status'] == 'unknown'


def test_reclaimed_preparing_attempt_cannot_reserve_budget_or_send(db, monkeypatch):
    consent()

    def lose_claim():
        with db.begin() as session:
            row = session.get(NotificationOutboxORM, service.event_id(item()))
            row.status = 'retry'
            row.attempts += 1
        return 'fixture-token'

    monkeypatch.setattr(service, '_access_token', lose_claim)
    with patch.object(service, 'due_items', return_value=[item()]), patch.object(service, 'wechat_json') as http:
        service.run_once(NOW)
    http.assert_not_called()
    assert service.subscription_status('owner', OPENID)['budgets']['template'] == 1
    assert service.history('owner')[0]['status'] == 'retry'
    service._finish(service.event_id(item()), 'accepted', attempt=1)
    assert service.history('owner')[0]['status'] == 'retry'


def test_future_due_event_is_not_selected_even_when_retry_time_has_passed(db):
    with db.begin() as session:
        session.add(NotificationOutboxORM(id='future', owner_id='owner', template_id='template', kind='dose',
            entity_id='plan', due_at=NOW + timedelta(days=1), status='pending', attempts=0,
            budget_reserved=False, next_attempt_at=NOW, updated_at=NOW))
    with patch.object(service, 'due_items', return_value=[]), patch.object(service, 'wechat_json') as http:
        assert service.run_once(NOW) == 0
    http.assert_not_called()
