"""AI features, all behind the thin provider interface in provider.py.

provider    - LLMProvider protocol, the default free-provider chain, and FakeProvider for tests
schema      - extraction format with a confidence on every field (JSON Schema + Pydantic)
extraction  - syllabus -> validated Extraction (cache, provider, rule-based fallback)
checks      - weights-sum and other sanity checks
review      - the review queue built from low-confidence fields and anomalies
eval        - accuracy scoring against hand-labelled sample syllabi
"""
from .provider import DefaultProvider, FakeProvider, LLMProvider, get_provider, set_provider

__all__ = ["DefaultProvider", "FakeProvider", "LLMProvider", "get_provider", "set_provider"]
