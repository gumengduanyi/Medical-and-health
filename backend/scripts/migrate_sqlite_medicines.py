"""Safely migrate non-sensitive medicine test data from SQLite to the app database.

The command is intentionally read-only unless ``--apply`` is supplied. It only
copies rows from ``medicines`` and always assigns the explicit destination owner.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import MetaData, Table, create_engine, inspect, select
from sqlalchemy.engine import Engine, URL


MEDICINE_FIELDS = (
    "id", "owner_id", "group_id", "batch_number", "low_stock_threshold",
    "expiry_days", "version", "deleted", "name", "dose", "specification",
    "manufacturer", "approval_number", "stock", "stock_unit", "stock_verified",
    "expire", "risk",
)
DEFAULTS: dict[str, Any] = {
    "owner_id": "", "group_id": "", "batch_number": "", "low_stock_threshold": 5,
    "expiry_days": 30, "version": 0, "deleted": False, "dose": "", "specification": "",
    "manufacturer": "", "approval_number": "", "stock": 0, "stock_unit": "",
    "stock_verified": False, "expire": "", "risk": "",
}


class MigrationError(RuntimeError):
    """Raised when the migration cannot safely continue."""


@dataclass
class MigrationReport:
    source_count: int = 0
    eligible_count: int = 0
    existing_count: int = 0
    planned_count: int = 0
    inserted_count: int = 0
    skipped_invalid_count: int = 0
    dry_run: bool = True


def _sqlite_url(value: str) -> str:
    if value.startswith("sqlite://"):
        return value
    return URL.create("sqlite", database=str(Path(value).expanduser().resolve())).render_as_string(hide_password=False)


def _table(engine: Engine, name: str) -> Table | None:
    if name not in inspect(engine).get_table_names():
        return None
    return Table(name, MetaData(), autoload_with=engine)


def _target_table(engine: Engine, apply: bool) -> Table:
    table = _table(engine, "medicines")
    if table is not None:
        return table
    from app.db.models import MedicineORM

    if apply:
        MedicineORM.__table__.create(engine, checkfirst=True)
        return _table(engine, "medicines") or MedicineORM.__table__
    # Metadata-only preview: never create a target table during dry-run.
    return MedicineORM.__table__


def _record(row: Any, target_columns: set[str], owner_id: str) -> dict[str, Any] | None:
    name = str(row.get("name") or "").strip()
    if not name:
        return None
    record = {field: (row.get(field) if row.get(field) is not None else DEFAULTS.get(field))
              for field in MEDICINE_FIELDS if field in target_columns}
    record["id"] = str(row.get("id") or "")
    record["name"] = name
    # Source ownership is never trusted or copied; use the explicit destination account.
    record["owner_id"] = owner_id
    for local_field in ("image_path", "ocr_output_dir"):
        if local_field in target_columns:
            record[local_field] = ""
    return record


def migrate(source_engine: Engine, target_engine: Engine, owner_id: str, *, apply: bool = False, batch_size: int = 500) -> MigrationReport:
    """Preview or insert medicine rows without updating any existing row."""
    owner_id = owner_id.strip()
    if not owner_id or len(owner_id) > 64:
        raise MigrationError("owner_id must be non-empty and at most 64 characters")
    if batch_size < 1:
        raise MigrationError("batch_size must be positive")
    source = _table(source_engine, "medicines")
    if source is None:
        raise MigrationError("source database has no medicines table")
    target = _target_table(target_engine, apply)
    target_columns = {column.name for column in target.columns}
    required = {"id", "owner_id", "name"}
    if not required.issubset(target_columns):
        raise MigrationError(f"target medicines table is missing required columns: {', '.join(sorted(required - target_columns))}")

    report = MigrationReport(dry_run=not apply)
    with source_engine.connect() as source_connection:
        source_rows = list(source_connection.execute(select(source).order_by(source.c.id)).mappings())
    report.source_count = len(source_rows)
    records = []
    for row in source_rows:
        record = _record(row, target_columns, owner_id)
        if record is None or not record["id"]:
            report.skipped_invalid_count += 1
            continue
        records.append(record)
    report.eligible_count = len(records)

    with (target_engine.begin() if apply else target_engine.connect()) as target_connection:
        for start in range(0, len(records), batch_size):
            batch = records[start:start + batch_size]
            ids = [record["id"] for record in batch]
            existing = set(target_connection.execute(select(target.c.id).where(target.c.id.in_(ids))).scalars())
            report.existing_count += len(existing)
            pending = [record for record in batch if record["id"] not in existing]
            report.planned_count += len(pending)
            if apply and pending:
                target_connection.execute(target.insert(), pending)
                report.inserted_count += len(pending)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Preview or safely migrate SQLite medicines into Docker MySQL")
    parser.add_argument("--source", default=str(Path(__file__).resolve().parents[2] / "health_assistant.db"), help="SQLite path or sqlite:// URL")
    parser.add_argument("--target-url", default=os.getenv("DATABASE_URL", ""), help="destination SQLAlchemy URL (defaults to DATABASE_URL)")
    parser.add_argument("--owner-id", required=True, help="destination account ID")
    parser.add_argument("--apply", action="store_true", help="perform inserts; without it the command is read-only")
    parser.add_argument("--batch-size", type=int, default=500)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.target_url:
        raise SystemExit("--target-url or DATABASE_URL is required")
    source_url = _sqlite_url(args.source)
    if not source_url.startswith("sqlite://") or source_url == args.target_url:
        raise SystemExit("--source must be a different SQLite database")
    source_engine = create_engine(source_url, connect_args={"check_same_thread": False})
    target_engine = create_engine(args.target_url, pool_pre_ping=True)
    try:
        report = migrate(source_engine, target_engine, args.owner_id, apply=args.apply, batch_size=args.batch_size)
    except MigrationError as exc:
        raise SystemExit(str(exc)) from exc
    finally:
        source_engine.dispose()
        target_engine.dispose()
    print(json.dumps(asdict(report), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
