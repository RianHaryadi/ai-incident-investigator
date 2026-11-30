"""Incident lifecycle: acknowledge + resolve + auto-resolve counter.

Revision ID: 0004_incident_lifecycle
Revises: 0003_investigation_runs
Create Date: 2026-10-29 12:00:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_incident_lifecycle"
down_revision: Union[str, None] = "0003_investigation_runs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "incidents",
        sa.Column("acknowledged_by", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "incidents",
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "incidents",
        sa.Column("resolved_by", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "incidents",
        sa.Column("resolution_note", sa.Text(), nullable=True),
    )
    op.add_column(
        "incidents",
        sa.Column(
            "consecutive_clear_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )


def downgrade() -> None:
    op.drop_column("incidents", "consecutive_clear_count")
    op.drop_column("incidents", "resolution_note")
    op.drop_column("incidents", "resolved_by")
    op.drop_column("incidents", "acknowledged_at")
    op.drop_column("incidents", "acknowledged_by")
