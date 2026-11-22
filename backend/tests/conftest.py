import os

# data_store initializes its database during import, before fixtures can patch it.
# Never let test collection migrate or seed a configured application database.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["REDIS_URL"] = ""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture(autouse=True)
def disable_background_ocr_queue(monkeypatch):
    # API fixtures use temporary databases; worker lifecycle is exercised explicitly.
    monkeypatch.setattr('app.main.start_scan_job_worker', lambda: None)
    monkeypatch.setattr('app.core.config.settings.reranker_enabled', False)


@pytest.fixture
def member_api_db(monkeypatch):
    from app.db import session as database
    from app.db import models, notification_models
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    database.Base.metadata.create_all(engine)
    monkeypatch.setattr(database, 'engine', engine)
    monkeypatch.setattr(database, 'SessionLocal', sessionmaker(bind=engine, expire_on_commit=False))
    yield engine
    engine.dispose()
