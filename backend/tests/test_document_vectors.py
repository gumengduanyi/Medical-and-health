from types import SimpleNamespace
from collections import OrderedDict

import pytest
from qdrant_client import QdrantClient
from qdrant_client.http.models import PointStruct

from app.services.ai import vector_service


def document(cid='kb-1', content='Fixture public knowledge', kind='knowledge', **metadata):
    return SimpleNamespace(id=cid, content=content, title='Fixture title', source_type=kind, metadata=metadata)


@pytest.fixture
def vectors(monkeypatch):
    monkeypatch.setattr(vector_service, '_DOCUMENT_EMBEDDINGS', OrderedDict())
    monkeypatch.setattr(vector_service, '_SEARCH_CACHE', OrderedDict())
    client = QdrantClient(location=':memory:')
    monkeypatch.setattr(vector_service.settings, 'vector_db_url', 'http://fixture')
    monkeypatch.setattr(vector_service.settings, 'vector_collection', 'fixture-documents')
    monkeypatch.setattr(vector_service, '_client', lambda: client)
    monkeypatch.setattr(vector_service, 'embedding_size', lambda: 2)
    calls = []
    def embed_texts(texts):
        calls.extend(texts)
        return [[1.0, 0.0] for _ in texts]
    monkeypatch.setattr(vector_service, 'embed_texts', embed_texts)
    yield client, calls
    client.close()


@pytest.mark.parametrize('chunk', [
    document(kind='profile'), document(kind='record'), document(kind='report_metric'),
    document(kind='medicine'), document(kind='visit'),
    document(profile_id='owner-a'), document(owner_id='owner-a'),
    document(member_id='member-a'),
    document(kind='drug_leaflet', review_status='pending_review'),
])
def test_private_and_unreviewed_data_cannot_be_embedded(vectors, chunk):
    client, calls = vectors
    with pytest.raises(ValueError, match='private data is forbidden'):
        vector_service.upsert_documents([chunk])
    assert calls == []
    assert client.get_collections().collections == []


def test_only_changed_document_is_reembedded_and_metadata_cannot_override_type(vectors):
    client, calls = vectors
    a = document()
    b = document('leaflet', 'Fixture approved summary', 'drug_leaflet',
                 review_status='approved', source_type='official_source_ai_summary')
    vector_service.upsert_documents([a, b])
    assert calls == [a.content, b.content]
    vector_service.upsert_documents([b, a])
    assert len(calls) == 2
    vector_service.upsert_documents([document(content='Updated public knowledge'), b])
    assert calls[-1] == 'Updated public knowledge' and len(calls) == 3
    stored = client.retrieve('fixture-documents', [vector_service._point_id('leaflet')])[0]
    assert stored.payload['source_type'] == 'drug_leaflet'


def test_embedding_cache_reuses_public_text_across_metadata_changes(vectors):
    client, calls = vectors
    original = document()
    vector_service.upsert_documents([original])
    vector_service.upsert_documents([document(content=original.content, title='Updated public title')])
    assert calls == [original.content]



def test_search_excludes_legacy_personal_and_pending_points(vectors):
    client, _ = vectors
    vector_service.upsert_documents([document(), document('approved', kind='drug_leaflet', review_status='approved')])
    payloads = [
        {'source_type': 'profile', 'profile_id': 'owner-a'},
        {'source_type': 'knowledge', 'owner_id': 'owner-a'},
        {'source_type': 'drug_leaflet', 'review_status': 'pending_review'},
        {'source_type': 'official_source_ai_summary', 'review_status': 'approved'},
    ]
    client.upsert('fixture-documents', [PointStruct(
        id=vector_service._point_id(str(i)), vector=[1., 0.],
        payload={'chunk_id': str(i), 'content': 'must not return', **payload})
        for i, payload in enumerate(payloads)])
    hits = vector_service.search('Fixture', limit=20)
    assert {hit.id for hit in hits} == {'kb-1', 'approved'}


def test_reranker_promotes_highest_scoring_candidate(monkeypatch):
    from app.services.ai import reranker_service
    first, second = SimpleNamespace(content='first'), SimpleNamespace(content='second')
    class Model:
        def predict(self, pairs, show_progress_bar=False):
            assert pairs == [('query', 'first'), ('query', 'second')]
            return [0.1, 0.9]
    monkeypatch.setattr(reranker_service.settings, 'reranker_enabled', True)
    monkeypatch.setattr(reranker_service, '_MODEL', Model())
    assert reranker_service.rerank('query', [first, second], 1) == [second]


def test_public_search_cache_reuses_embedding_and_invalidates_after_upsert(vectors, monkeypatch):
    client, _ = vectors
    doc = document()
    vector_service.upsert_documents([doc])
    embeddings = []
    monkeypatch.setattr(vector_service, 'embed_text', lambda text: embeddings.append(text) or [1.0, 0.0])
    first = vector_service.search('高血压管理')
    second = vector_service.search('高血压管理')
    assert first == second and embeddings == ['高血压管理']

    vector_service.upsert_documents([document(content='Updated public knowledge')])
    vector_service.search('高血压管理')
    assert embeddings == ['高血压管理', '高血压管理']


def test_shared_cache_survives_worker_memory_reset_and_follows_current_corpus_revision(vectors, monkeypatch):
    from app.services.ai import shared_cache
    client, _ = vectors
    stored = {}

    class Cache:
        def get(self, key):
            return stored.get(key)

        def setex(self, key, ttl, value):
            assert ttl == 600
            stored[key] = value

    monkeypatch.setattr(shared_cache.settings, 'redis_url', 'redis://fixture')
    monkeypatch.setattr(shared_cache, '_client', lambda _: Cache())
    vector_service.upsert_documents([document()])
    embeddings = []
    monkeypatch.setattr(vector_service, 'embed_text', lambda text: embeddings.append(text) or [1., 0.])
    first = vector_service.search('public question fixture', corpus_revision='revision-one')
    vector_service._SEARCH_CACHE.clear()
    assert vector_service.search('public question fixture', corpus_revision='revision-one') == first
    assert len(embeddings) == 1 and len(stored) == 1
    assert all('public question fixture' not in key and 'public question fixture' not in value for key, value in stored.items())
    vector_service.upsert_documents([document(content='Updated public knowledge')])
    updated = vector_service.search('public question fixture', corpus_revision='revision-two')
    assert len(embeddings) == 2 and updated[0].content == 'Updated public knowledge'


def test_unavailable_or_malformed_shared_cache_queries_the_public_source(vectors, monkeypatch, caplog):
    from app.services.ai import shared_cache
    from redis.exceptions import ConnectionError
    client, _ = vectors
    vector_service.upsert_documents([document()])
    monkeypatch.setattr(shared_cache.settings, 'redis_url', 'redis://sensitive-password@fixture')

    class Unavailable:
        def get(self, key):
            raise ConnectionError('sensitive-password')

        def setex(self, *args):
            raise ConnectionError('sensitive-password')

    monkeypatch.setattr(shared_cache, '_client', lambda _: Unavailable())
    monkeypatch.setattr(vector_service, 'embed_text', lambda _: [1., 0.])
    assert vector_service.search('fixture', corpus_revision='one')[0].id == 'kb-1'
    assert 'unavailable' in caplog.text and 'sensitive-password' not in caplog.text
    vector_service._SEARCH_CACHE.clear()
    monkeypatch.setattr(shared_cache, 'get', lambda _: [{'id': 'private', 'title': 'private', 'source_type': 'knowledge',
        'content': 'private', 'score': 1., 'metadata': {'member_id': 'other-member'}}])
    monkeypatch.setattr(shared_cache, 'set', lambda *_: None)
    assert vector_service.search('fixture', corpus_revision='one')[0].id == 'kb-1'
    assert 'Rejected invalid' in caplog.text


def test_search_passes_configured_hnsw_ef_to_qdrant(vectors, monkeypatch):
    client, _ = vectors
    vector_service.upsert_documents([document()])
    monkeypatch.setattr(vector_service.settings, 'rag_vector_cache_seconds', 0)
    monkeypatch.setattr(vector_service.settings, 'rag_vector_hnsw_ef', 64)
    calls = []
    search = client.search
    def capture(*args, **kwargs):
        calls.append(kwargs['search_params'].hnsw_ef)
        return search(*args, **kwargs)
    monkeypatch.setattr(client, 'search', capture)
    monkeypatch.setattr(vector_service, 'embed_text', lambda _: [1., 0.])
    vector_service.search('Fixture')
    assert calls == [64]


def test_reconciliation_audits_then_deletes_only_selected_legacy_points(vectors):
    client, calls = vectors
    keep = document()
    vector_service.upsert_documents([keep, document('stale')])
    client.upsert('fixture-documents', [
        PointStruct(id=vector_service._point_id('private'), vector=[1., 0.],
                    payload={'source_type': 'report_metric', 'profile_id': 'owner-a', 'content': 'private'}),
        PointStruct(id=vector_service._point_id('unknown'), vector=[1., 0.],
                    payload={'source_type': 'unrelated', 'content': 'preserve unknown data'}),
    ])
    calls.clear()
    audit = vector_service.reconcile_documents([keep])
    assert audit == {'apply': False, 'private_points': 1, 'stale_documents': 1, 'documents': 1}
    assert calls == []
    assert client.count('fixture-documents').count == 4
    vector_service.reconcile_documents([keep], apply=True)
    points, _ = client.scroll('fixture-documents', limit=10)
    assert {point.id for point in points} == {vector_service._point_id('kb-1'), vector_service._point_id('unknown')}
    assert calls == []


def test_failed_sync_never_deletes_existing_vectors(vectors, monkeypatch):
    client, _ = vectors
    vector_service.upsert_documents([document()])
    client.upsert('fixture-documents', [PointStruct(
        id=vector_service._point_id('private'), vector=[1., 0.],
        payload={'source_type': 'profile', 'profile_id': 'owner-a'})])
    def fail(_):
        raise RuntimeError('Fixture embedding unavailable')
    monkeypatch.setattr(vector_service, 'embed_texts', fail)
    with pytest.raises(RuntimeError):
        vector_service.reconcile_documents([document(content='changed')], apply=True)
    assert client.count('fixture-documents').count == 2


def test_embed_texts_sends_one_normalized_batch_to_ollama(monkeypatch):
    calls = []
    monkeypatch.setattr(vector_service.settings, 'embedding_model', 'fixture-embed')
    monkeypatch.setattr(vector_service, '_ollama_json', lambda path, payload: (
        calls.append((path, payload)) or {'embeddings': [[3, 4], [0, 2]]}
    ))
    vectors = vector_service.embed_texts([' first ', 'second'])
    assert len(calls) == 1
    assert calls[0] == ('/api/embed', {'model': 'fixture-embed', 'input': ['first', 'second']})
    assert vectors == [[0.6, 0.8], [0.0, 1.0]]


def test_embed_texts_uses_legacy_endpoint_only_when_batch_api_is_unsupported(monkeypatch):
    calls = []
    monkeypatch.setattr(vector_service.settings, 'embedding_model', 'fixture-embed')
    def embed(path, payload):
        calls.append(path)
        if path == '/api/embed':
            raise vector_service.error.HTTPError(path, 404, 'unsupported', {}, None)
        return {'embedding': [1, 0]}
    monkeypatch.setattr(vector_service, '_ollama_json', embed)
    assert vector_service.embed_texts(['a', 'b']) == [[1.0, 0.0], [1.0, 0.0]]
    assert calls == ['/api/embed', '/api/embeddings', '/api/embeddings']


@pytest.mark.parametrize('response', [
    {'embeddings': [[1.0]]},
    {'embeddings': [[1.0], [float('nan')]]},
    {'embeddings': [[1.0], [1.0, 2.0]]},
])
def test_embed_texts_rejects_invalid_batches(monkeypatch, response):
    monkeypatch.setattr(vector_service, '_ollama_json', lambda *_: response)
    with pytest.raises(ValueError):
        vector_service.embed_texts(['a', 'b'])
