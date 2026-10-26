"""Database access for services."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Service


def list_services(session: Session) -> list[Service]:
    return list(
        session.scalars(select(Service).order_by(Service.name, Service.environment))
    )


def get_or_create(
    session: Session,
    *,
    name: str,
    environment: str,
) -> Service:
    """Return the service row, creating it if needed.

    A concurrent request may insert the same ``(name, environment)`` first. The
    unique constraint turns that into an ``IntegrityError``; the insert runs in a
    savepoint so the failure can be handled without discarding the surrounding
    ingestion transaction.
    """

    stmt = select(Service).where(
        Service.name == name, Service.environment == environment
    )
    existing = session.scalar(stmt)
    if existing is not None:
        return existing

    service = Service(name=name, environment=environment)
    try:
        with session.begin_nested():
            session.add(service)
            session.flush()
    except IntegrityError:
        existing = session.scalar(stmt)
        if existing is None:
            raise
        return existing

    return service
