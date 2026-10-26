"""Detection incident metadata and evidence deduplication.

Adds the columns the deterministic detection engine needs on ``incidents`` and
the partial unique indexes that make incident/evidence upserts idempotent.

The migration is written to run against an empty database (``0001`` then
``0002``) and to be a no-op with respect to existing row contents: every new
column has a server default.

Revision ID: 0002_detection_incident_fields
Revises: 0001_initial_schema
Create Date: 2026-10-23 10:00:00+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_detection_incident_fields"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "incidents",
        sa.Column(
            "rule_id",
            sa.String(length=100),
            server_default="unknown",
            nullable=False,
        ),
    )
    op.add_column(
        "incidents",
        sa.Column(
            "occurrence_count",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
    )
    op.add_column(
        "incidents",
        sa.Column(
            "last_detected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_incidents_occurrence_count_positive",
        "incidents",
        "occurrence_count >= 1",
    )

    # At most one *active* incident per fingerprint. Resolved/closed incidents
    # are retained as history and do not participate in the uniqueness rule.
    op.create_index(
        "uq_incidents_active_fingerprint",
        "incidents",
        ["fingerprint"],
        unique=True,
        postgresql_where=sa.text("status NOT IN ('resolved', 'closed')"),
    )

    # Evidence deduplication: one row per source record per incident. Partial
    # indexes because the source columns are nullable and NULLs are distinct in
    # a regular PostgreSQL UNIQUE constraint.
    op.create_index(
        "uq_incident_evidence_telemetry_event",
        "incident_evidence",
        ["incident_id", "telemetry_event_id"],
        unique=True,
        postgresql_where=sa.text("telemetry_event_id IS NOT NULL"),
    )
    op.create_index(
        "uq_incident_evidence_metric_point",
        "incident_evidence",
        ["incident_id", "metric_point_id"],
        unique=True,
        postgresql_where=sa.text("metric_point_id IS NOT NULL"),
    )
    op.create_index(
        "uq_incident_evidence_deployment_event",
        "incident_evidence",
        ["incident_id", "deployment_event_id"],
        unique=True,
        postgresql_where=sa.text("deployment_event_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_incident_evidence_deployment_event", table_name="incident_evidence"
    )
    op.drop_index(
        "uq_incident_evidence_metric_point", table_name="incident_evidence"
    )
    op.drop_index(
        "uq_incident_evidence_telemetry_event", table_name="incident_evidence"
    )
    op.drop_index("uq_incidents_active_fingerprint", table_name="incidents")
    op.drop_constraint(
        "ck_incidents_occurrence_count_positive", "incidents", type_="check"
    )
    op.drop_column("incidents", "last_detected_at")
    op.drop_column("incidents", "occurrence_count")
    op.drop_column("incidents", "rule_id")
