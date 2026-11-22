"""Read the revision by default; explicit apply requires confirmed backup."""
import argparse
import json

from sqlalchemy import create_engine
from alembic.migration import MigrationContext
from app.core.config import settings
from app.db.migrations import HEAD, upgrade


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--confirm-backup', action='store_true')
    args = parser.parse_args()
    if args.apply and not args.confirm_backup:
        parser.error('--apply requires --confirm-backup; stop API and worker writes first')
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            before = MigrationContext.configure(connection).get_current_revision()
        if args.apply:
            upgrade(engine)
        with engine.connect() as connection:
            after = MigrationContext.configure(connection).get_current_revision()
        print(json.dumps({'before': before, 'after': after, 'target': HEAD, 'applied': args.apply}))
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()
