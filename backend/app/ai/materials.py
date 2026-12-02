"""Study materials from the student's own notes: flashcards and practice questions for an exam,
each tied to one of the exam's topics.

The model gets the notes and the exam's topic list and returns JSON (MATERIALS_SCHEMA). Then, in
code, before anything is saved:
  - every item must quote the line of the notes it came from, and that quote must really be in the
    notes (whitespace and case ignored). Items that can't show where they came from are dropped, so
    cards stay about the student's material instead of whatever the model happens to know;
  - multiple-choice questions need 2-6 distinct choices with the answer among them;
  - the topic must be one of the exam's topics (case-insensitive) or it is left untopiced;
    topics the model suggests that don't exist yet are returned separately so the student can add them;
  - duplicates (same front) are removed and sizes are capped.
The notes are only used for this one request: they're never stored or logged.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .provider import LLMProvider, get_provider

MAX_NOTES = 40_000
MAX_CARDS = 30
MAX_QUESTIONS = 15

MATERIALS_SCHEMA = {
    "type": "object",
    "properties": {
        "flashcards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"front": {"type": "string"}, "back": {"type": "string"}, "topic": {"type": "string"}, "source": {"type": "string"}},
                "required": ["front", "back", "topic", "source"],
            },
        },
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "choices": {"type": "array", "items": {"type": "string"}},
                    "answer": {"type": "string"},
                    "explanation": {"type": "string"},
                    "topic": {"type": "string"},
                    "source": {"type": "string"},
                },
                "required": ["question", "choices", "answer", "explanation", "topic", "source"],
            },
        },
        "new_topics": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["flashcards", "questions", "new_topics"],
}

SYSTEM = f"""You make study materials from a student's own notes for an upcoming exam.
Use only what is in the notes. Do not add facts from elsewhere.
- flashcards: up to {MAX_CARDS}. front = a short question or term, back = the answer in 1-3 sentences.
- questions: up to {MAX_QUESTIONS} practice questions that test understanding, not just recall. Give 4 choices
  for multiple choice (answer must be one of them, word for word), or an empty choices list for a short-answer question.
  explanation = why the answer is right.
- topic: pick the matching topic from the exam's topic list, word for word. If none fits, use "".
- source: copy, word for word, the sentence or line of the notes the item is based on.
- new_topics: important topics in the notes that are missing from the list (at most 5).
Math may use LaTeX between $...$."""


@dataclass
class Material:
    kind: str  # card | question
    prompt: str
    answer: str
    choices: list[str] = field(default_factory=list)
    explanation: str = ""
    topic: str = ""
    source: str = ""


@dataclass
class Generated:
    items: list[Material] = field(default_factory=list)
    dropped: int = 0
    new_topics: list[str] = field(default_factory=list)
    truncated: bool = False
    method: str = ""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def grounded(source: str, notes_norm: str) -> bool:
    q = _norm(source).strip(" .\"'-*")
    return len(q) >= 12 and q in notes_norm


def generate(notes: str, exam_title: str, topics: list[str], provider: LLMProvider | None = None) -> Generated:
    """Raises provider errors (QuotaError/LLMError) to the caller; there is no rule-based fallback."""
    provider = provider or get_provider()
    out = Generated(truncated=len(notes) > MAX_NOTES)
    notes = notes[:MAX_NOTES]
    topic_list = "\n".join(f"- {t}" for t in topics) or "(none yet)"
    prompt = f"Exam: {exam_title}\n\nThe exam's topics:\n{topic_list}\n\nNotes:\n\"\"\"\n{notes}\n\"\"\""
    data, out.method = provider.generate_json(SYSTEM, prompt, MATERIALS_SCHEMA)
    notes_norm = _norm(notes)
    by_lower = {t.lower(): t for t in topics}
    seen: set[str] = set()

    def topic_of(raw: dict) -> str:
        return by_lower.get(_norm(raw.get("topic", "")), "")

    def keep(m: Material, raw: dict) -> None:
        key = _norm(m.prompt)
        if not key or key in seen or not m.answer.strip() or not grounded(raw.get("source", ""), notes_norm):
            out.dropped += 1
            return
        seen.add(key)
        out.items.append(m)

    for c in list(data.get("flashcards") or [])[: MAX_CARDS * 2]:
        if sum(i.kind == "card" for i in out.items) >= MAX_CARDS:
            break
        keep(Material("card", str(c.get("front", ""))[:300].strip(), str(c.get("back", ""))[:800].strip(), topic=topic_of(c), source=str(c.get("source", ""))[:300]), c)
    for q in list(data.get("questions") or [])[: MAX_QUESTIONS * 2]:
        if sum(i.kind == "question" for i in out.items) >= MAX_QUESTIONS:
            break
        choices = [str(x).strip()[:300] for x in (q.get("choices") or []) if str(x).strip()]
        answer = str(q.get("answer", "")).strip()[:600]
        if choices and (len(set(choices)) != len(choices) or not 2 <= len(choices) <= 6 or answer not in choices):
            out.dropped += 1
            continue
        keep(Material("question", str(q.get("question", ""))[:600].strip(), answer, choices, str(q.get("explanation", ""))[:800].strip(), topic_of(q), str(q.get("source", ""))[:300]), q)
    have = set(by_lower)
    out.new_topics = [t.strip()[:120] for t in (data.get("new_topics") or []) if t and t.strip() and t.strip().lower() not in have][:5]
    return out
