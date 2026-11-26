import pytest

from scripts import sync_ai_documents
from app.services.ai import rag_service
from app.services.ai import vector_service


def test_index_maintenance_defaults_to_audit(monkeypatch, capsys):
    chunks = [object()]
    seen = []
    monkeypatch.setattr(rag_service, 'build_corpus', lambda: chunks)
    def audit(documents, *, apply):
        seen.append((documents, apply))
        return {'apply': apply, 'private_points': 3}
    monkeypatch.setattr(vector_service, 'reconcile_documents', audit)
    assert sync_ai_documents.main([]) == 0
    assert seen == [(chunks, False)]
    assert '"apply": false' in capsys.readouterr().out


def test_index_cleanup_requires_old_writer_confirmation():
    with pytest.raises(SystemExit) as exc:
        sync_ai_documents.main(['--apply'])
    assert exc.value.code == 2


def test_database_failure_does_not_run_index_cleanup(monkeypatch):
    def fail():
        raise RuntimeError('Fixture database unavailable')
    def forbidden(*a, **k):
        raise AssertionError('Index cleanup must not run after database failure')
    monkeypatch.setattr(rag_service, 'build_corpus', fail)
    monkeypatch.setattr(vector_service, 'reconcile_documents', forbidden)
    assert sync_ai_documents.main(['--apply', '--confirm-legacy-writers-stopped']) == 1
