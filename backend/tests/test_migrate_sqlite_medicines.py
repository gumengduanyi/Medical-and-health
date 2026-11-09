from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, inspect, text

from scripts.migrate_sqlite_medicines import migrate


def _engines(tmp_path):
    source = create_engine(f"sqlite:///{tmp_path / 'source.db'}")
    target = create_engine(f"sqlite:///{tmp_path / 'target.db'}")
    with source.begin() as connection:
        connection.execute(text("""
            CREATE TABLE medicines (
                id VARCHAR(64) PRIMARY KEY, name VARCHAR(128) NOT NULL,
                dose VARCHAR(255) NOT NULL, stock INTEGER NOT NULL,
                expire VARCHAR(32) NOT NULL, risk VARCHAR(255) NOT NULL,
                owner_id VARCHAR(64) NOT NULL DEFAULT '', image_path VARCHAR(1024) NOT NULL DEFAULT ''
            )
        """))
        connection.execute(text("""
            INSERT INTO medicines (id, name, dose, stock, expire, risk, owner_id, image_path) VALUES
            ('m-1', '测试药品', '10mg', 2, '2027-01-01', '', 'source-owner', '/private/source.jpg'),
            ('bad', '   ', '', 0, '', '', 'source-owner', '')
        """))
    with target.begin() as connection:
        connection.execute(text("""
            CREATE TABLE medicines (
                id VARCHAR(64) PRIMARY KEY, owner_id VARCHAR(64) NOT NULL,
                name VARCHAR(128) NOT NULL, dose VARCHAR(255) NOT NULL DEFAULT '',
                stock INTEGER NOT NULL DEFAULT 0, expire VARCHAR(32) NOT NULL DEFAULT '',
                risk VARCHAR(255) NOT NULL DEFAULT '', image_path VARCHAR(1024) NOT NULL DEFAULT ''
            )
        """))
    return source, target


def test_preview_is_read_only_and_reassigns_owner(tmp_path):
    source, target = _engines(tmp_path)
    report = migrate(source, target, "destination", batch_size=1)
    assert report.dry_run is True
    assert report.planned_count == 1
    assert report.inserted_count == 0
    assert inspect(target).get_table_names() == ["medicines"]
    with target.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM medicines")).scalar_one() == 0


def test_apply_is_idempotent_and_does_not_copy_source_owner_or_local_paths(tmp_path):
    source, target = _engines(tmp_path)
    first = migrate(source, target, "destination", apply=True)
    second = migrate(source, target, "destination", apply=True)
    assert first.inserted_count == 1
    assert second.inserted_count == 0
    assert second.existing_count == 1
    with target.connect() as connection:
        row = connection.execute(text("SELECT id, owner_id, name, image_path FROM medicines")).one()
        assert tuple(row) == ("m-1", "destination", "测试药品", "")
