import pytest
from sqlalchemy import create_engine, text

from scripts.database_snapshot import snapshot


def test_restored_rows_are_verified_even_if_migration_adds_tables_and_columns():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE records (id INTEGER PRIMARY KEY, value TEXT)"))
        connection.execute(text("INSERT INTO records VALUES (1, 'original'), (2, 'preserved')"))
    original = snapshot(engine)
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE records ADD COLUMN projected TEXT"))
        connection.execute(text("CREATE TABLE new_runtime_table (id INTEGER PRIMARY KEY)"))
    assert snapshot(engine, original) == original
    with engine.begin() as connection:
        connection.execute(text("UPDATE records SET value='changed' WHERE id=1"))
    with pytest.raises(ValueError, match="records"):
        snapshot(engine, original)
    engine.dispose()
