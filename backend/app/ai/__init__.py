"""AI features, all behind the thin provider interface in provider.py.

provider    - LLMProvider protocol, the default free-provider chain, and FakeProvider for tests
schema      - extraction format with a confidence on every field (JSON Schema + Pydantic)
extraction  - syllabus -> validated Extraction (cache, provider, rule-based fallback)
checks      - weights-sum and other sanity checks
review      - the review queue built from low-confidence fields and anomalies
eval        - accuracy scoring against hand-labelled sample syllabi
agent/tools/guard - the planner chat agent, its tools, and the invented-facts guard
reconcile   - Canvas vs syllabus pairing and mismatches (deterministic, no model call)
changes     - changes found in pasted announcements, grounded against the message
materials   - flashcards and practice questions from the student's notes, grounded in them
"""
from .provider import DefaultProvider, FakeProvider, LLMProvider, get_provider, set_provider

__all__ = ["DefaultProvider", "FakeProvider", "LLMProvider", "get_provider", "set_provider"]
