"""Investigation run metadata and final status lifecycle (T5).

* Replaces the provisional investigation statuses (``succeeded`` /
  ``insufficient_evidence``) with the runtime lifecycle
  ``queued -> running -> completed | failed``. Insufficient evidence is now a
  *conclusion* on a completed run, not a separate status.
* Adds audit columns: ``latency_ms``, ``error_code``, ``requires_human_review``.
* Adds a partial unique index preventing two queued/running investigations for
  the same incident.

Revision ID: 0003_investigation_runs
Revises: 0002_detection_incident_fields
Create Date: 2026-10-23 12:00:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_investigation_runs"
down_revision: Union[str, None] = "0002_detection_incident_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD_STATUSES = (
    "queued",
    "running",
    "succeeded",
    "failed",
    "insufficient_evidence",
)
_NEW_STATUSES = ("queued", "running", "completed", "failed")


def _in_clause(values: Sequence[str]) -> str:
    return "status IN (" + ", ".join(f"'{value}'" for value in values) + ")"


def upgrade() -> None:
    # Preserve old rows: both terminal success states become ``completed``.
    op.execute(
        "UPDATE investigations SET status = 'completed'"
        " WHERE status IN ('succeeded', 'insufficient_evidence')"
    )
    op.drop_constraint("investigation_status", "investigations", type_="check")
    op.create_check_constraint(
        "investigation_status", "investigations", _in_clause(_NEW_STATUSES)
    )

    op.add_column(
        "investigations", sa.Column("latency_ms", sa.Integer(), nullable=True)
    )
    op.add_column(
        "investigations",
        sa.Column("error_code", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "investigations",
        sa.Column(
            "requires_human_review",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )

    op.create_index(
        "uq_investigations_active_incident",
        "investigations",
        ["incident_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_investigations_active_incident", table_name="investigations"
    )
    op.drop_column("investigations", "requires_human_review")
    op.drop_column("investigations", "error_code")
    op.drop_column("investigations", "latency_ms")

    op.execute("UPDATE investigations SET status = 'succeeded' WHERE status = 'completed'")
    op.drop_constraint("investigation_status", "investigations", type_="check")
    op.create_check_constraint(
        "investigation_status", "investigations", _in_clause(_OLD_STATUSES)
    )
