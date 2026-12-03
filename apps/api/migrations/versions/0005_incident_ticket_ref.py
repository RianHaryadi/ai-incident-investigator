"""Incident ticket reference: link an incident to the ticket it produced.

Revision ID: 0005_incident_ticket_ref
Revises: 0004_incident_lifecycle
Create Date: 2026-12-02 10:00:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_incident_ticket_ref"
down_revision: Union[str, None] = "0004_incident_lifecycle"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "incidents",
        sa.Column("ticket_id", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "incidents",
        sa.Column("ticket_url", sa.String(length=500), nullable=True),
    )
    # Partial index: only incidents that actually carry a ticket are indexed,
    # and lookups are always "find the incident for this ticket id".
    op.create_index(
        "ix_incidents_ticket_id",
        "incidents",
        ["ticket_id"],
        unique=False,
        postgresql_where=sa.text("ticket_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_incidents_ticket_id", table_name="incidents")
    op.drop_column("incidents", "ticket_url")
    op.drop_column("incidents", "ticket_id")
