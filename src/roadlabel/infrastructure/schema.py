"""Trackable project-database initialization and integrity checks."""

from __future__ import annotations

import shutil
from pathlib import Path

from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.orm import Session

from .models import Base, SchemaMeta

SCHEMA_VERSION = 1


class SchemaError(RuntimeError):
    pass


def initialize_schema(engine: Engine) -> None:
    """Create the initial schema or verify that its version is supported."""

    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        current = session.scalar(select(SchemaMeta).where(SchemaMeta.key == "schema_version"))
        if current is None:
            session.add(SchemaMeta(key="schema_version", value=str(SCHEMA_VERSION)))
        elif int(current.value) != SCHEMA_VERSION:
            raise SchemaError(f"unsupported schema version: {current.value}")
    assert_integrity(engine)


def assert_integrity(engine: Engine) -> None:
    """Run SQLite integrity and foreign-key checks."""

    with engine.connect() as connection:
        result = connection.scalar(text("PRAGMA integrity_check"))
        foreign_key_errors = connection.execute(text("PRAGMA foreign_key_check")).all()
    if result != "ok" or foreign_key_errors:
        raise SchemaError(f"database integrity check failed: {result}, foreign_keys={foreign_key_errors}")


def backup_database(database_path: str | Path) -> Path | None:
    """Create a recoverable backup before a future schema upgrade."""

    source = Path(database_path).resolve()
    if not source.exists():
        return None
    target = source.with_suffix(source.suffix + ".bak")
    shutil.copy2(source, target)
    return target


def schema_has_required_tables(engine: Engine) -> bool:
    return set(Base.metadata.tables).issubset(inspect(engine).get_table_names())

