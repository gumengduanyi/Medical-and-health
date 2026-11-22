"""Verify restored/migrated databases without exporting health values to logs."""
import argparse
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
from pathlib import Path

from sqlalchemy import MetaData, Table, create_engine, inspect, select


def encode(value):
    if isinstance(value, bytes):
        return {"bytes": value.hex()}
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError("Unsupported database snapshot value type")


def snapshot(engine, baseline=None):
    tables = baseline["tables"] if baseline else {
        name: {} for name in inspect(engine).get_table_names() if name != "alembic_version"
    }
    result = {}
    with engine.connect() as connection, connection.begin():
        for name, previous in sorted(tables.items()):
            table = Table(name, MetaData(), autoload_with=connection)
            names = previous.get("columns", list(table.c.keys()))
            missing = set(names) - set(table.c.keys())
            if missing:
                raise ValueError("Snapshot columns missing in " + name)
            columns = [table.c[column] for column in names]
            digest = hashlib.sha256()
            count = 0
            order = list(table.primary_key.columns) or columns
            for row in connection.execute(select(*columns).order_by(*order)):
                digest.update(json.dumps(list(row), ensure_ascii=False, default=encode,
                                         allow_nan=False, separators=(",", ":")).encode())
                digest.update(b"\n")
                count += 1
            result[name] = {"columns": names, "rows": count, "digest": digest.hexdigest()}
    output = {"tables": result}
    if baseline is not None and output != baseline:
        changed = [name for name in result if result[name] != baseline["tables"][name]]
        raise ValueError("Original database values changed in: " + ", ".join(changed))
    return output


def main():
    from app.core.config import settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    baseline = json.loads(args.baseline.read_text()) if args.baseline else None
    engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
    try:
        result = snapshot(engine, baseline)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
        print(json.dumps({"tables_verified": len(result["tables"]), "matches_baseline": baseline is not None}))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
