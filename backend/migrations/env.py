from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import settings


def migrate(connection):
    context.configure(connection=connection, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get('connection')
if connection is not None:
    migrate(connection)
elif context.is_offline_mode():
    raise RuntimeError('This migration requires an online connection for data preflight')
else:
    engine = create_engine(settings.database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        migrate(connection)
