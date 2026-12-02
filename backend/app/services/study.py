"""Exam study sheets.

The AI returns structured JSON (topics, formulas in LaTeX, practice questions, a day-by-day plan) so the
frontend can lay it out nicely and render the math, and `to_latex` can turn it into a .tex file
(two-column cheat sheet) that compiles in Overleaf or any TeX install.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from ..models import Event

SCHEMA = {
    "type": "object",
    "properties": {
        "overview": {"type": "string"},
        "covers": {"type": "array", "items": {"type": "string"}},
        "covers_from_syllabus": {"type": "boolean"},
        "topics": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "summary": {"type": "string"},
                    "points": {"type": "array", "items": {"type": "string"}},
                    "formulas": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"label": {"type": "string"}, "latex": {"type": "string"}},
                            "required": ["label", "latex"],
                            "additionalProperties": False,
                        },
                    },
                    "terms": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"term": {"type": "string"}, "definition": {"type": "string"}},
                            "required": ["term", "definition"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["name", "summary", "points", "formulas", "terms"],
                "additionalProperties": False,
            },
        },
        "practice": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "answer": {"type": "string"},
                    "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
                },
                "required": ["question", "answer", "difficulty"],
                "additionalProperties": False,
            },
        },
        "plan": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "day": {"type": "integer", "description": "days from today: 0 = today"},
                    "focus": {"type": "string"},
                    "tasks": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["day", "focus", "tasks"],
                "additionalProperties": False,
            },
        },
        "tips": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["overview", "covers", "covers_from_syllabus", "topics", "practice", "plan", "tips"],
    "additionalProperties": False,
}

SYSTEM = """You write one-page exam study sheets for college students, as JSON.

You get the course, the exam (title, date, what it covers) and the syllabus text.

- overview: one or two sentences: what the exam is, what it covers, how much it counts.
- covers: the chapters/units/topics the syllabus lists for this exam, in the syllabus's own words. \
covers_from_syllabus is true if the syllabus says what the exam covers, false if you inferred it \
from what is taught before the exam date.
- topics: 3 to 6 topics. For each: a one-sentence summary, 2 to 5 short key points, formulas \
(only if the subject really has them; empty list otherwise) and 1 to 4 key terms with short definitions.
- practice: 5 to 8 exam-style questions with short worked answers, mixed difficulty.
- plan: study days counted from today: day 0 is today and the exam is on the day number you are \
given. Give one entry for every day from 0 up to and including the exam day (if that is more than 10 \
days, pick the 10 most useful days and spread them out). The exam-day entry is a short final review. \
Each entry has a short focus and 2 to 4 concrete tasks.
- tips: 2 to 4 short, specific tips for this exam.

Math: write formulas in the "latex" field as plain LaTeX math with no dollar signs, e.g. \
"T(n) = 2T(n/2) + O(n)" or "\\\\frac{a}{b}". Inside any other text, write math inline between single \
dollar signs, e.g. "runs in $O(n \\\\log n)$". Never use $$ or \\\\( \\\\). Never use a dollar sign for money.

Keep every string short; it must fit about two printed pages. Be accurate. Never claim the \
professor said something the syllabus doesn't say."""


def prompt(ev: Event, syllabus_text: str) -> str:
    c = ev.course
    today = date.today()
    days = (ev.due_date - today).days
    other = sorted(
        (e for e in c.events if e.id != ev.id and e.confirmed and e.listing != "calendar" and e.due_date <= ev.due_date),
        key=lambda e: e.due_date,
    )[-15:]
    lines = [
        f"Today: {today.isoformat()} ({today:%A})",
        f"Course: {c.code} {c.name}".strip(),
    ]
    if c.description:
        lines.append(f"Course description: {c.description}")
    lines += [
        f"Exam: {ev.title} ({ev.type}) on {ev.due_date.isoformat()} ({ev.due_date:%A}), {days} days from today",
        f"Plan days: 0 = today ({today:%a %b %d}) ... {max(days, 0)} = exam day ({ev.due_date:%a %b %d})",
        f"What the syllabus says it covers: {ev.description or '(not stated)'}",
        f"Grade weight: {ev.weight or '(not stated)'}",
    ]
    if ev.source_text:
        lines.append(f"Syllabus line: {ev.source_text}")
    if other:
        lines.append("Earlier items in this course: " + "; ".join(f"{e.due_date:%b %d} {e.title}: {e.description}" for e in other))
    text = (syllabus_text or "").strip()
    if text:
        lines.append(f"\n<syllabus>\n{text[:60_000]}\n</syllabus>")
    lines.append("\nWrite the study sheet.")
    return "\n".join(lines)


def clean(data: dict, ev: Event) -> dict:
    """Trim the AI's JSON to sane sizes and drop plan days outside today..exam day."""
    s = lambda v, n=600: str(v or "").strip()[:n]  # noqa: E731
    today, exam = date.today(), ev.due_date
    plan, seen = [], set()
    for p in data.get("plan") or []:
        # The AI numbers days from today (reliable); older sheets used ISO dates.
        try:
            d = today + timedelta(days=int(p["day"])) if "day" in p else date.fromisoformat(str(p.get("date", ""))[:10])
        except (ValueError, TypeError, KeyError):
            continue
        if today <= d <= max(exam, today) and d not in seen:
            seen.add(d)
            plan.append({"date": d.isoformat(), "focus": s(p.get("focus"), 200), "tasks": [s(t, 300) for t in (p.get("tasks") or [])][:5]})
    return {
        "overview": s(data.get("overview"), 800),
        "covers": [s(c, 200) for c in (data.get("covers") or [])][:12],
        "covers_from_syllabus": bool(data.get("covers_from_syllabus")),
        "topics": [
            {
                "name": s(t.get("name"), 120),
                "summary": s(t.get("summary"), 400),
                "points": [s(p, 300) for p in (t.get("points") or [])][:6],
                "formulas": [
                    {"label": s(f.get("label"), 120), "latex": s(f.get("latex"), 400)}
                    for f in (t.get("formulas") or [])
                    if f.get("latex")
                ][:5],
                "terms": [
                    {"term": s(x.get("term"), 80), "definition": s(x.get("definition"), 300)}
                    for x in (t.get("terms") or [])
                    if x.get("term")
                ][:5],
            }
            for t in (data.get("topics") or [])
            if t.get("name")
        ][:8],
        "practice": [
            {
                "question": s(q.get("question"), 600),
                "answer": s(q.get("answer"), 1000),
                "difficulty": q.get("difficulty") if q.get("difficulty") in ("easy", "medium", "hard") else "medium",
            }
            for q in (data.get("practice") or [])
            if q.get("question")
        ][:10],
        "plan": sorted(plan, key=lambda p: p["date"])[:12],
        "tips": [s(t, 300) for t in (data.get("tips") or [])][:5],
    }


# ---------------------------------------------------------------- LaTeX export

_TEX_ESC = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
    "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}


def _esc(text: str) -> str:
    return "".join(_TEX_ESC.get(ch, ch) for ch in text)


def tex_text(text: str) -> str:
    """Escape prose but keep $...$ inline math as-is."""
    parts = re.split(r"(\$[^$\n]+\$)", text or "")
    return "".join(p if p.startswith("$") and p.endswith("$") and len(p) > 2 else _esc(p) for p in parts)


def to_latex(sheet: dict, ev: Event) -> str:
    c = ev.course
    title = f"{c.code}: {ev.title}"
    meta = [ev.due_date.strftime("%A, %B %d, %Y").replace(" 0", " ")]
    if ev.weight:
        meta.append(f"{ev.weight} of your grade")
    out = [
        r"\documentclass[10pt]{article}",
        r"\usepackage[margin=0.6in]{geometry}",
        r"\usepackage[T1]{fontenc}",
        r"\usepackage{lmodern}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{multicol}",
        r"\usepackage{enumitem}",
        r"\usepackage[dvipsnames]{xcolor}",
        r"\usepackage{titlesec}",
        r"\usepackage{tcolorbox}",
        r"\definecolor{ink}{HTML}{18203A}",
        r"\definecolor{hi}{HTML}{FFF3B0}",
        r"\setlist{nosep,leftmargin=*}",
        r"\titleformat{\section}{\large\bfseries\color{ink}}{}{0pt}{}",
        r"\titleformat{\subsection}{\normalsize\bfseries}{}{0pt}{}",
        r"\titlespacing*{\section}{0pt}{8pt}{3pt}",
        r"\titlespacing*{\subsection}{0pt}{5pt}{2pt}",
        r"\setlength{\parindent}{0pt}",
        r"\setlength{\columnsep}{18pt}",
        r"\pagestyle{empty}",
        r"\begin{document}",
        r"{\LARGE\bfseries " + _esc(title) + r"}\\[2pt]",
        r"{\small " + " --- ".join(_esc(m) for m in meta) + r"}",
        r"\vspace{4pt}\hrule\vspace{6pt}",
    ]
    if sheet.get("overview"):
        out.append(r"\begin{tcolorbox}[colback=hi,colframe=hi,boxsep=2pt,left=4pt,right=4pt,top=2pt,bottom=2pt]" + tex_text(sheet["overview"]) + r"\end{tcolorbox}")
    out.append(r"\begin{multicols}{2}")
    if sheet.get("covers"):
        label = "What it covers" + ("" if sheet.get("covers_from_syllabus") else " (best guess)")
        out += [r"\section*{" + _esc(label) + "}", r"\begin{itemize}"] + [r"\item " + tex_text(x) for x in sheet["covers"]] + [r"\end{itemize}"]
    if sheet.get("topics"):
        out.append(r"\section*{Key ideas}")
        for t in sheet["topics"]:
            out.append(r"\subsection*{" + tex_text(t["name"]) + "}")
            if t.get("summary"):
                out.append(tex_text(t["summary"]) + r"\par")
            if t.get("points"):
                out += [r"\begin{itemize}"] + [r"\item " + tex_text(p) for p in t["points"]] + [r"\end{itemize}"]
            for f in t.get("formulas") or []:
                label = (r"\textit{" + tex_text(f["label"]) + r"}\\ ") if f.get("label") else ""
                out.append(r"\smallskip{\small " + label + r"}\(\displaystyle " + f["latex"] + r"\)\par\smallskip")
            if t.get("terms"):
                out += [r"\begin{description}"] + [r"\item[" + tex_text(x["term"]) + "] " + tex_text(x["definition"]) for x in t["terms"]] + [r"\end{description}"]
    if sheet.get("tips"):
        out += [r"\section*{Tips}", r"\begin{itemize}"] + [r"\item " + tex_text(x) for x in sheet["tips"]] + [r"\end{itemize}"]
    if sheet.get("practice"):
        out += [r"\section*{Practice questions}", r"\begin{enumerate}"]
        out += [r"\item " + tex_text(q["question"]) + r" {\footnotesize\color{gray}(" + q["difficulty"] + ")}" for q in sheet["practice"]]
        out.append(r"\end{enumerate}")
    if sheet.get("plan"):
        out += [r"\section*{Study plan}", r"\begin{description}"]
        for p in sheet["plan"]:
            d = date.fromisoformat(p["date"])
            tasks = "; ".join(tex_text(x) for x in p["tasks"])
            out.append(r"\item[" + d.strftime("%a %b %d").replace(" 0", " ") + "] " + r"\textbf{" + tex_text(p["focus"]) + "}" + (r" \\ " + tasks if tasks else ""))
        out.append(r"\end{description}")
    out.append(r"\end{multicols}")
    if sheet.get("practice"):
        out += [r"\vspace{6pt}\hrule", r"\section*{Answers}", r"\begin{multicols}{2}\begin{enumerate}\small"]
        out += [r"\item " + tex_text(q["answer"]) for q in sheet["practice"]]
        out.append(r"\end{enumerate}\end{multicols}")
    out.append(r"\end{document}")
    return "\n".join(out) + "\n"
