import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text

from app.db.migrations import HEAD, check_revision, config, upgrade


def test_versioned_migration_preserves_legacy_rows_and_is_repeatable(tmp_path):
    engine = create_engine('sqlite:///' + str(tmp_path / 'migration.db'))
    with engine.begin() as connection:
        command.upgrade(config(connection), '0001_legacy')
        connection.execute(text("INSERT INTO users VALUES ('owner','fixture','Fixture','',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"))
        connection.execute(text("INSERT INTO health_profiles VALUES ('legacy-profile','','Legacy','',0,0,0,'无','无','')"))
        connection.execute(text("INSERT INTO medical_records VALUES ('record','owner','Fixture','2026-11-01','已确认','original')"))
        connection.execute(text("INSERT INTO medical_record_items VALUES ('metric','record',0,'Fixture','<5.10','x','raw range','normal')"))
    upgrade(engine)
    check_revision(engine)
    upgrade(engine)
    with engine.connect() as connection:
        assert connection.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == HEAD
        assert connection.execute(text('SELECT member_id FROM medical_records')).scalar_one() is not None
        row = connection.execute(text('SELECT value,numeric_value,value_comparator,value_kind FROM medical_record_items')).one()
        assert row[0] == '<5.10' and row[2:] == ('<', 'qualified')
        row = connection.execute(text('SELECT owner_id,member_id,allergy,allergy_status FROM health_profiles')).one()
        assert row == ('', None, '无', 'unknown')
    indexes = inspect(engine).get_indexes('medicines')
    assert any(i['column_names'] == ['owner_id'] for i in indexes)
    assert any(i['column_names'] == ['group_id'] for i in indexes)
    assert len(inspect(engine).get_foreign_keys('medicine_plans')) == 2
    assert inspect(engine).has_table('ocr_jobs')
    assert inspect(engine).has_table('ocr_queue_lock')
    assert inspect(engine).has_table('auth_sessions')
    assert inspect(engine).has_table('rate_limit_buckets')
    assert 'content' in {column['name'] for column in inspect(engine).get_columns('upload_assets')}
    with engine.connect() as connection:
        assert connection.execute(text('SELECT id FROM ocr_queue_lock')).scalar_one() == 1
    ocr_indexes = inspect(engine).get_indexes('ocr_jobs')
    assert any(index['column_names'] == ['status', 'created_at', 'id'] for index in ocr_indexes)
    assert any(fk['referred_table'] == 'upload_assets' for fk in inspect(engine).get_foreign_keys('ocr_jobs'))
    engine.dispose()


def test_migration_aborts_before_adding_columns_for_unknown_account(tmp_path):
    engine = create_engine('sqlite:///' + str(tmp_path / 'invalid.db'))
    with engine.begin() as connection:
        command.upgrade(config(connection), '0001_legacy')
        connection.execute(text("INSERT INTO medical_records VALUES ('record','nonexistent','Fixture','','已确认','original')"))
    with pytest.raises(RuntimeError, match='Unknown account'):
        upgrade(engine)
    assert 'member_id' not in {c['name'] for c in inspect(engine).get_columns('medical_records')}
    engine.dispose()
