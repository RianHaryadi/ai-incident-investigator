"""SQLAlchemy models.

Importing this package registers every table on ``app.core.database.Base`` so
Alembic's ``target_metadata`` sees the complete schema.
"""

from app.models.auth import DashboardSession
from app.models.deployment import DeploymentEvent
from app.models.incident import Incident, IncidentEvidence
from app.models.investigation import (
    HypothesisEvidence,
    Investigation,
    InvestigationHypothesis,
)
from app.models.service import Service
from app.models.telemetry import MetricPoint, TelemetryEvent

__all__ = [
    "DashboardSession",
    "DeploymentEvent",
    "HypothesisEvidence",
    "Incident",
    "IncidentEvidence",
    "Investigation",
    "InvestigationHypothesis",
    "MetricPoint",
    "Service",
    "TelemetryEvent",
]
