"""Database configuration and SQLAlchemy base definitions."""

import os
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


DEFAULT_DATABASE_URL = URL.create(
    "sqlite",
    database=str(Path(__file__).resolve().with_name("expense_tracker.db")),
).render_as_string(hide_password=False)


class Base(DeclarativeBase):
    """Provide the shared SQLAlchemy declarative base for application models."""


def create_database_engine(database_url: str | URL | None = None) -> Engine:
    """Create an SQLAlchemy engine for the configured or supplied database URL.

    Args:
        database_url: Optional SQLAlchemy URL; when omitted, the
            EXPENSE_TRACKER_DATABASE_URL environment variable or the local
            SQLite database is used.

    Returns:
        A configured SQLAlchemy engine.

    Raises:
        sqlalchemy.exc.ArgumentError: If the supplied database URL is invalid.
    """
    resolved_url = database_url or os.getenv(
        "EXPENSE_TRACKER_DATABASE_URL", DEFAULT_DATABASE_URL
    )
    parsed_url = make_url(resolved_url)
    connect_args = (
        {"check_same_thread": False}
        if parsed_url.drivername.startswith("sqlite")
        else {}
    )
    return create_engine(parsed_url, connect_args=connect_args)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a session factory bound to the provided database engine.

    Args:
        engine: Engine that sessions created by this factory will use.

    Returns:
        A SQLAlchemy session factory with explicit transaction boundaries.
    """
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)
