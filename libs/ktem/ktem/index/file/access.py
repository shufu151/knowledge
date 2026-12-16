"""Shared access helpers for file-index sources."""

from sqlalchemy import or_, select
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
        # Keep the permission predicate in SQL so a large library does not load
        # every source into the API process. Older records without a visibility
        # value remain private and are therefore only visible to their owner.
        visibility = Source.note["visibility"].as_string()
        return session.scalars(
            select(Source)
            .where(or_(Source.user == user_id, visibility == "public"))
            .order_by(Source.date_created.desc())
        ).all()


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
