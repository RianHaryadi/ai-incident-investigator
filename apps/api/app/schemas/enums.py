"""Domain enums shared by the API, services, and persistence layers.

These values are part of the domain contract. Change them deliberately and
update docs/architecture.md together with the affected migrations.
"""

from enum import Enum


class Severity(str, Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class IncidentStatus(str, Enum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    RESOLVED = "resolved"
    CLOSED = "closed"


class InvestigationStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class InvestigationConclusion(str, Enum):
    """Conclusion values accepted from the investigation provider.

    ``insufficient_evidence`` is a successful run that deliberately reports it
    could not form a hypothesis; provider/validation failures are represented
    by the ``failed`` investigation status instead.
    """

    LIKELY_CAUSE = "likely_cause"
    POSSIBLE_CAUSE = "possible_cause"
    UNCERTAIN = "uncertain"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class EvidenceType(str, Enum):
    LOG = "log"
    METRIC = "metric"
    DEPLOYMENT = "deployment"
