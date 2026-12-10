"""Shared access helpers for file-index sources."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from ktem.db.engine import engine


def source_visibility(source) -> str:
    """Return a source's visibility, treating older records as private."""
    note = source.note or {}
    return "public" if note.get("visibility") == "public" else "private"


def list_accessible_sources(index, user_id: str) -> list:
    """Return sources owned by the user and sources shared with all users."""
    Source = index._resources["Source"]
    with Session(engine) as session:
        sources = session.scalars(
            select(Source).order_by(Source.date_created.desc())
        ).all()
        # Source.note is JSON and its path-query syntax differs across SQLite,
        # PostgreSQL, and other supported SQL backends. Apply the visibility rule
        # to the loaded records so older databases and all backends agree.
        return [
            source
            for source in sources
            if source.user == user_id or source_visibility(source) == "public"
        ]


def get_accessible_source(index, file_id: str, user_id: str):
    """Return a source when it is accessible to the user."""
    Source = index._resources["Source"]
    with Session(engine) as session:
        source = session.get(Source, file_id)
        if source is None:
            return None
        if source.user == user_id or source_visibility(source) == "public":
            return source
        return None
