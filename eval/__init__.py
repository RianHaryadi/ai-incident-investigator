"""Held-out evaluation harness for the AI Incident Investigator.

The harness runs the real backend investigation pipeline (prompt builder,
mock provider, schema/evidence validation, persistence) against a versioned
held-out dataset. Ground-truth labels live in ``eval/labels`` and are only
loaded by the scorer *after* all investigations have completed.

The mock provider is a deterministic regression baseline. Metrics from this
harness describe pipeline behaviour and mock behaviour, not the quality of a
production LLM.
"""

__all__ = ["__version__"]

__version__ = "1.0.0"
