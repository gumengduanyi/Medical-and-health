"""Explicit versioned migrations, never an implicit production startup ALTER."""
from pathlib import Path

HEAD = '0005_runtime_controls'


def config(connection=None):
    from alembic.config import Config
    cfg = Config(str(Path(__file__).resolve().parents[2] / 'alembic.ini'))
    if connection is not None:
        cfg.attributes['connection'] = connection
    return cfg


def upgrade(engine):
    from alembic import command
    from sqlalchemy import text
    with engine.connect() as connection:
        locked = False
        try:
            if engine.dialect.name == 'mysql':
                locked = connection.execute(text("SELECT GET_LOCK('health_assistant_schema_migration', 30)")).scalar_one() == 1
                if not locked:
                    raise RuntimeError('Another database migration holds the schema lock')
                connection.commit()
            with connection.begin():
                command.upgrade(config(connection), 'head')
        finally:
            if locked:
                connection.execute(text("SELECT RELEASE_LOCK('health_assistant_schema_migration')"))
                connection.commit()


def check_revision(engine):
    from alembic.migration import MigrationContext
    with engine.connect() as connection:
        revision = MigrationContext.configure(connection).get_current_revision()
    if revision != HEAD:
        raise RuntimeError('Database revision is not ' + HEAD + '; back up and run python -m scripts.migrate_database --apply --confirm-backup before starting APIs')
