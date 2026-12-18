import logging
import time

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(settings.database_url, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
logger = logging.getLogger(__name__)
from app.db.persistence import install
install()


def _init_db_once() -> None:
    from app.db import models, notification_models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    if "medicines" in inspect(engine).get_table_names():
        columns = {column["name"] for column in inspect(engine).get_columns("medicines")}
        additions = {
            "owner_id": "VARCHAR(64) NOT NULL DEFAULT ''",
            "group_id": "VARCHAR(80) NOT NULL DEFAULT ''",
            "batch_number": "VARCHAR(128) NOT NULL DEFAULT ''",
            "low_stock_threshold": "INTEGER NOT NULL DEFAULT 5",
            "expiry_days": "INTEGER NOT NULL DEFAULT 30",
            "version": "INTEGER NOT NULL DEFAULT 0",
            "deleted": "BOOLEAN NOT NULL DEFAULT FALSE",
            "stock_unit": "VARCHAR(64) NOT NULL DEFAULT ''",
            "stock_verified": "BOOLEAN NOT NULL DEFAULT FALSE",
            "specification": "VARCHAR(128) NOT NULL DEFAULT ''",
            "manufacturer": "VARCHAR(255) NOT NULL DEFAULT ''",
            "approval_number": "VARCHAR(128) NOT NULL DEFAULT ''",
            "image_path": "VARCHAR(1024) NOT NULL DEFAULT ''",
            "ocr_output_dir": "VARCHAR(1024) NOT NULL DEFAULT ''",
        }
        with engine.begin() as connection:
            for name, definition in additions.items():
                if name not in columns:
                    connection.execute(text(f"ALTER TABLE medicines ADD COLUMN {name} {definition}"))
    for table_name in ("health_profiles", "medical_records", "reports", "upload_assets"):
        if table_name in inspect(engine).get_table_names():
            columns = {column["name"] for column in inspect(engine).get_columns(table_name)}
            if "owner_id" not in columns:
                with engine.begin() as connection:
                    connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN owner_id VARCHAR(64) NOT NULL DEFAULT ''"))
            indexes = {index["name"] for index in inspect(engine).get_indexes(table_name)}
            if f"ix_{table_name}_owner_id" not in indexes:
                with engine.begin() as connection:
                    connection.execute(text(f"CREATE INDEX ix_{table_name}_owner_id ON {table_name} (owner_id)"))
    if "content" not in {column["name"] for column in inspect(engine).get_columns("upload_assets")}:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE upload_assets ADD COLUMN content BLOB NULL"))
    if "medical_record_items" in inspect(engine).get_table_names():
        columns = {column["name"] for column in inspect(engine).get_columns("medical_record_items")}
        if "position" not in columns:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "ALTER TABLE medical_record_items "
                        "ADD COLUMN position INTEGER NOT NULL DEFAULT 0"
                    )
                )
    if "drug_leaflets" in inspect(engine).get_table_names():
        columns = {column["name"] for column in inspect(engine).get_columns("drug_leaflets")}
        additions = {
            "confirmed_by": "VARCHAR(64) NOT NULL DEFAULT ''",
            "confirmed_at": "DATETIME NULL",
            "index_status": "VARCHAR(32) NOT NULL DEFAULT 'pending'",
            "reviewed_by": "VARCHAR(64) NOT NULL DEFAULT ''",
            "reviewed_at": "DATETIME NULL",
            "review_note": "VARCHAR(1024) NOT NULL DEFAULT ''",
        }
        with engine.begin() as connection:
            for name, definition in additions.items():
                if name not in columns:
                    connection.execute(text(f"ALTER TABLE drug_leaflets ADD COLUMN {name} {definition}"))


def init_db() -> None:
    from app.db.migrations import check_revision
    for attempt in range(1, settings.database_startup_retries + 1):
        try:
            if engine.dialect.name == 'sqlite':
                _init_db_once()
            else:
                check_revision(engine)
            return
        except OperationalError:
            if attempt == settings.database_startup_retries:
                raise
            delay = min(settings.database_startup_retry_seconds * (2 ** (attempt - 1)), 5.0)
            logger.warning(
                "Database unavailable during initialization (attempt %d/%d); retrying in %.1fs.",
                attempt,
                settings.database_startup_retries,
                delay,
            )
            time.sleep(delay)