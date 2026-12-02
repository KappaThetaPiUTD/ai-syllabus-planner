"""The syllabus extraction format: every field carries a confidence in [0, 1].

`EXTRACTION_SCHEMA` (JSON Schema) is sent to the model so it answers in this shape; `Extraction`
(Pydantic) then validates whatever comes back, coercing small slips (a confidence of "0.9" or 1.4,
a missing field) instead of failing the whole syllabus.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

EVENT_TYPES = ["exam", "quiz", "homework", "project", "reading", "lab", "presentation", "other"]
COURSE_FIELDS = ["code", "name", "instructor", "instructor_email", "semester", "school", "location", "meeting_times", "office_hours", "description"]


def _conf(v: Any) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.5
    return 0.0 if f != f else max(0.0, min(1.0, f))  # NaN -> 0


class Field_(BaseModel):
    """A value plus how sure the model is about it."""

    value: str = ""
    confidence: float = 0.5

    @field_validator("value", mode="before")
    @classmethod
    def _str(cls, v: Any) -> str:
        return "" if v is None else str(v).strip()

    @field_validator("confidence", mode="before")
    @classmethod
    def _c(cls, v: Any) -> float:
        return _conf(v)


def _field(v: Any) -> Any:
    """Accept a bare value where a {value, confidence} object was expected."""
    if isinstance(v, dict) or isinstance(v, Field_):
        return v
    return {"value": v, "confidence": 0.5}


class CourseInfo(BaseModel):
    code: Field_ = Field(default_factory=Field_)
    name: Field_ = Field(default_factory=Field_)
    instructor: Field_ = Field(default_factory=Field_)
    instructor_email: Field_ = Field(default_factory=Field_)
    semester: Field_ = Field(default_factory=Field_)
    school: Field_ = Field(default_factory=Field_)
    location: Field_ = Field(default_factory=Field_)
    meeting_times: Field_ = Field(default_factory=Field_)
    office_hours: Field_ = Field(default_factory=Field_)
    description: Field_ = Field(default_factory=Field_)

    @model_validator(mode="before")
    @classmethod
    def _wrap(cls, data: Any) -> Any:
        return {k: _field(v) for k, v in (data or {}).items()} if isinstance(data, dict) else data


class CategoryOut(BaseModel):
    name: str
    weight: str = ""  # as written, e.g. "40%"; "" if not stated
    drop_lowest: int = 0
    confidence: float = 0.5

    @field_validator("confidence", mode="before")
    @classmethod
    def _c(cls, v: Any) -> float:
        return _conf(v)

    @field_validator("drop_lowest", mode="before")
    @classmethod
    def _d(cls, v: Any) -> int:
        try:
            return max(0, int(float(v or 0)))
        except (TypeError, ValueError):
            return 0

    @field_validator("weight", mode="before")
    @classmethod
    def _w(cls, v: Any) -> str:
        return "" if v is None else str(v).strip()


class LetterCutoff(BaseModel):
    letter: str
    min: float


class Grading(BaseModel):
    categories: list[CategoryOut] = Field(default_factory=list)
    letter_scale: list[LetterCutoff] = Field(default_factory=list)
    late_policy: Field_ = Field(default_factory=Field_)
    other_policies: Field_ = Field(default_factory=Field_)

    @model_validator(mode="before")
    @classmethod
    def _wrap(cls, data: Any) -> Any:
        if isinstance(data, list):  # old format: grading was just the category list
            data = {"categories": [{"name": g.get("category", g.get("name", "")), "weight": g.get("weight", ""), "confidence": g.get("confidence", 0.8)} for g in data if isinstance(g, dict)]}
        if isinstance(data, dict):
            for k in ("late_policy", "other_policies"):
                if k in data:
                    data[k] = _field(data[k])
            data["categories"] = [c for c in data.get("categories") or [] if isinstance(c, dict) and str(c.get("name", "")).strip()]
            data["letter_scale"] = [c for c in data.get("letter_scale") or [] if isinstance(c, dict) and c.get("letter")]
        return data


class EventOut(BaseModel):
    title: Field_ = Field(default_factory=Field_)
    type: Field_ = Field(default_factory=lambda: Field_(value="other"))
    date: Field_ = Field(default_factory=Field_)  # YYYY-MM-DD
    time: Field_ = Field(default_factory=Field_)  # HH:MM or ""
    weight: Field_ = Field(default_factory=Field_)
    description: str = ""
    source_text: str = ""

    @model_validator(mode="before")
    @classmethod
    def _wrap(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        # old format: flat values + one confidence for the whole item
        overall = d.pop("confidence", None)
        for k in ("title", "type", "date", "time", "weight"):
            if k in d and not isinstance(d[k], dict):
                d[k] = {"value": d[k], "confidence": overall if overall is not None else 0.5}
        for k in ("description", "source_text"):
            d[k] = "" if d.get(k) is None else str(d.get(k))
        return d

    @field_validator("type")
    @classmethod
    def _type(cls, v: Field_) -> Field_:
        if v.value not in EVENT_TYPES:
            return Field_(value="other", confidence=min(v.confidence, 0.5))
        return v

    @property
    def min_confidence(self) -> float:
        return min(self.title.confidence, self.type.confidence, self.date.confidence)


class Extraction(BaseModel):
    is_syllabus: bool = True
    not_syllabus_reason: str = ""
    course: CourseInfo = Field(default_factory=CourseInfo)
    grading: Grading = Field(default_factory=Grading)
    summary: str = ""
    events: list[EventOut] = Field(default_factory=list)

    @field_validator("events", mode="before")
    @classmethod
    def _events(cls, v: Any) -> Any:
        return [e for e in (v or []) if isinstance(e, dict)]


# ---------------------------------------------------------------- JSON Schema for the model

def _f(desc: str = "", enum: list[str] | None = None) -> dict:
    value: dict = {"type": "string"}
    if desc:
        value["description"] = desc
    if enum:
        value["enum"] = enum
    return {
        "type": "object",
        "properties": {"value": value, "confidence": {"type": "number"}},
        "required": ["value", "confidence"],
        "additionalProperties": False,
    }


EXTRACTION_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "is_syllabus": {"type": "boolean"},
        "not_syllabus_reason": {"type": "string"},
        "course": {
            "type": "object",
            "properties": {k: _f() for k in COURSE_FIELDS},
            "required": COURSE_FIELDS,
            "additionalProperties": False,
        },
        "grading": {
            "type": "object",
            "properties": {
                "categories": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "weight": {"type": "string", "description": "as written, e.g. 40%; empty if not stated"},
                            "drop_lowest": {"type": "integer"},
                            "confidence": {"type": "number"},
                        },
                        "required": ["name", "weight", "drop_lowest", "confidence"],
                        "additionalProperties": False,
                    },
                },
                "letter_scale": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"letter": {"type": "string"}, "min": {"type": "number"}},
                        "required": ["letter", "min"],
                        "additionalProperties": False,
                    },
                },
                "late_policy": _f(),
                "other_policies": _f(),
            },
            "required": ["categories", "letter_scale", "late_policy", "other_policies"],
            "additionalProperties": False,
        },
        "summary": {"type": "string"},
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": _f(),
                    "type": _f(enum=EVENT_TYPES),
                    "date": _f("YYYY-MM-DD"),
                    "time": _f("HH:MM 24-hour, or empty"),
                    "weight": _f("e.g. 20%, or empty"),
                    "description": {"type": "string"},
                    "source_text": {"type": "string"},
                },
                "required": ["title", "type", "date", "time", "weight", "description", "source_text"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["is_syllabus", "not_syllabus_reason", "course", "grading", "summary", "events"],
    "additionalProperties": False,
}
