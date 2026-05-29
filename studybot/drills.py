"""Misconception drills + sanity-check drills.

Both share the multi-part drill shape (parts with a prompt + a hidden reference
answer, graded by a short LLM reasoning call) and the `practice.py` lifecycle.

- Misconception drills are HARVESTED for free from the student's own history:
  questions they got a 'misconception' error tag on, reusing the misconceptions
  already stored on the question (no generation needed).
- Sanity-check drills are GENERATED per formula (limiting-case + dimensional
  analysis) via the shared Claude-CLI dispatch.

Reference answers are never sent to the browser until a part has been attempted.
"""
from __future__ import annotations

import json
import re
from typing import Any

from . import practice
from .db import connect
from .llm_dispatch import generate_json, resolve_provider_and_model
from .logsetup import get_logger
from .schema_check import validate_required

log = get_logger(__name__)


# ---------- shared part grading (LLM reasoning) ----------

_GRADE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"grade": {"type": "integer"}, "feedback": {"type": "string"}},
    "required": ["grade", "feedback"],
}

_MISC_SYSTEM = (
    "You are grading a student's response to a physics MISCONCEPTION drill. The student is shown a "
    "common wrong belief and must explain why it is wrong and state the correct physics. You are given "
    "the authoritative correction. Grade how well the student's explanation (a) identifies WHY the belief "
    "is wrong and (b) states the correct physics. Return JSON {grade: 0-5, feedback: <one or two sentences>}. "
    "Be lenient about phrasing, strict about physical correctness. 5 = fully correct and complete; "
    "0 = absent or endorses the misconception."
)

_SANITY_SYSTEM = (
    "You are grading a student's reasoning on a physics SANITY-CHECK drill — either a limiting-case "
    "question (how a result behaves as a variable tends to 0 or infinity, and why) or a dimensional-"
    "analysis question (are the units/dimensions consistent). You are given the model reasoning. Grade "
    "the correctness and completeness of the student's reasoning. Return JSON {grade: 0-5, feedback: "
    "<one or two sentences>}. Reward correct qualitative reasoning even if phrased differently."
)


def _grade_system(kind: str) -> str:
    return _MISC_SYSTEM if kind == "misconception" else _SANITY_SYSTEM


def grade_part(item: dict, part_index: int, answer: str) -> dict:
    """LLM-grade one drill part against its hidden reference. Reveals the reference after."""
    parts = (item.get("payload") or {}).get("parts", [])
    if not (0 <= part_index < len(parts)):
        return {"ok": False, "error": "part out of range"}
    part = parts[part_index]
    reference = part.get("reference", "")
    answer = (answer or "").strip()
    reveal = {"reference": reference}
    if not answer:
        return {"ok": True, "grade": 0, "score": 0.0,
                "feedback": "No answer entered.", **reveal}
    user_text = (
        f"Prompt shown to student:\n{part.get('prompt', '')}\n\n"
        f"Authoritative reference answer:\n{reference}\n\n"
        f"Student's response:\n{answer}\n"
    )
    try:
        raw = generate_json(system=_grade_system(item["kind"]), user_text=user_text, schema=_GRADE_SCHEMA)
        res = validate_required(raw, _GRADE_SCHEMA, where="drill grade")
        grade = max(0, min(5, int(res.get("grade", 0))))
        return {"ok": True, "grade": grade, "score": round(grade / 5.0, 3),
                "feedback": res.get("feedback") or "", **reveal}
    except Exception as e:
        log.warning("drill grade failed: %s", e)
        return {"ok": True, "grade": 0, "score": 0.0,
                "feedback": "Couldn't auto-grade; compare your answer with the reference below.", **reveal}


def public_view(item: dict) -> dict:
    """Data sent to the browser to start a drill — prompts only, no references."""
    payload = item.get("payload") or {}
    parts = payload.get("parts", [])
    return {
        "item_id": item["id"],
        "kind": item["kind"],
        "title": item.get("prompt_md") or ("Misconception drill" if item["kind"] == "misconception" else "Sanity check"),
        "intro_md": payload.get("question_text") or payload.get("intro_md") or "",
        "n_parts": len(parts),
        "parts": [{"index": i, "prompt": p.get("prompt", ""), "type": p.get("type", "")} for i, p in enumerate(parts)],
    }


def record_completion(item_id: int, *, grades: list[int]) -> dict:
    """Record a finished drill: average the per-part 0-5 grades into one SM-2 attempt."""
    from .practice import record_practice_attempt
    grades = [max(0, min(5, int(g))) for g in (grades or [])]
    if not grades:
        grades = [0]
    avg = sum(grades) / len(grades)
    sm2 = int(round(avg))
    score = round(avg / 5.0, 3)
    attempt_id = record_practice_attempt(
        item_id=item_id, user_answer=None, score=score, sm2_grade=sm2, hints_used=0,
        feedback=f"avg {avg:.1f}/5 across {len(grades)} part(s)",
    )
    with connect() as conn:
        row = conn.execute("SELECT next_review FROM practice_schedule WHERE item_id = ?", (item_id,)).fetchone()
    return {"attempt_id": attempt_id, "score": score, "sm2_grade": sm2,
            "next_review": row["next_review"] if row else None}


# ---------- misconception drills (harvested, no generation) ----------

def _split_misconception(bullet: str) -> tuple[str, str]:
    """Split a stored bullet 'wrong belief — correction' into (claim, correction).

    Stored misconception bullets are written as a wrong belief plus a one-line
    correction. We present only the claim and reveal the full bullet as reference.
    Falls back to (whole, whole) when no separator is found.
    """
    for sep in (" — ", " – ", " -- ", ": ", " — "):
        if sep in bullet:
            claim, correction = bullet.split(sep, 1)
            return claim.strip(), correction.strip()
    m = re.split(r"\s[—–-]\s", bullet, maxsplit=1)
    if len(m) == 2:
        return m[0].strip(), m[1].strip()
    return bullet.strip(), bullet.strip()


def harvest_misconceptions(subject_id: int, *, limit: int = 200) -> int:
    """Create/refresh misconception drill items from the student's own error history.

    One card per question on which a 'misconception' error tag was recorded, reusing
    the misconceptions already stored on that question. Returns the number of cards.
    """
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT a.question_id AS qid, q.misconceptions AS misc, q.text AS qtext,
                   MIN(qt.topic_id) AS topic_id
            FROM attempts a
            JOIN questions q ON q.id = a.question_id
            JOIN question_topics qt ON qt.question_id = q.id
            JOIN topics t ON t.id = qt.topic_id
            WHERE t.subject_id = ?
              AND a.error_tags LIKE '%misconception%'
              AND q.misconceptions IS NOT NULL AND q.misconceptions != ''
            GROUP BY a.question_id
            LIMIT ?
            """,
            (subject_id, limit),
        ).fetchall()

    created = 0
    for r in rows:
        try:
            bullets = json.loads(r["misc"])
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(bullets, list) or not bullets:
            continue
        parts = []
        for b in bullets:
            if not isinstance(b, str) or not b.strip():
                continue
            claim, correction = _split_misconception(b)
            parts.append({
                "type": "misconception",
                "prompt": f'A student believes: "{claim}". Explain precisely why this is wrong and state the correct physics.',
                "reference": b.strip() if correction == claim else correction,
            })
        if not parts:
            continue
        practice.upsert_item(
            topic_id=r["topic_id"], kind="misconception", source_question_id=r["qid"],
            prompt_md="Misconception drill", payload={"parts": parts, "question_text": ""},
        )
        created += 1
    return created


# ---------- sanity-check drills (generated per formula) ----------

_SANITY_GEN_SYSTEM = (
    "Create 2-4 short SANITY-CHECK questions about a given physics formula, of two types:\n"
    "- 'limiting': what happens to the result as one variable tends to 0 or to infinity (or some other "
    "instructive limit), and why — testing whether the student can verify a formula by its limits.\n"
    "- 'dimensional': whether the units/dimensions are consistent, or which of a couple of candidate "
    "expressions is dimensionally impossible.\n"
    "For EACH question provide: type, prompt (the question; KaTeX $...$ allowed), and expected_reasoning "
    "(a concise model answer the grader will compare against). Tie every question tightly to the GIVEN "
    "formula. Include at least one 'limiting' and one 'dimensional' when sensible."
)

_SANITY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "parts": {
            "type": "array",
            "minItems": 2,
            "maxItems": 4,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "type": {"type": "string", "enum": ["limiting", "dimensional"]},
                    "prompt": {"type": "string"},
                    "expected_reasoning": {"type": "string"},
                },
                "required": ["type", "prompt", "expected_reasoning"],
            },
        },
    },
    "required": ["parts"],
}


def generate_sanity_check(formula_id: int, *, force: bool = False) -> dict:
    """Return the cached sanity-check drill for a formula, generating it if needed."""
    if not force:
        existing = practice.find_item("sanity_check", formula_id=formula_id)
        if existing and existing.get("payload"):
            return existing

    with connect() as conn:
        f = conn.execute(
            "SELECT id, topic_id, name, latex, vars_json FROM formulas WHERE id = ?", (formula_id,),
        ).fetchone()
        if not f:
            raise ValueError(f"Formula {formula_id} not found")
    provider, model = resolve_provider_and_model(None)
    user_text = (
        f"Formula: {f['name']}\n"
        f"LaTeX: {f['latex']}\n"
        f"Variables: {f['vars_json'] or '{}'}\n\n"
        "Produce the sanity-check questions per the schema."
    )
    raw = generate_json(system=_SANITY_GEN_SYSTEM, user_text=user_text, schema=_SANITY_SCHEMA, model=model)
    data = validate_required(raw, _SANITY_SCHEMA, where="sanity-check generation")

    parts = []
    for p in data.get("parts", []):
        prompt = (p.get("prompt") or "").strip()
        ref = (p.get("expected_reasoning") or "").strip()
        if not prompt or not ref:
            continue
        parts.append({"type": p.get("type", "limiting"), "prompt": prompt, "reference": ref})
    if not parts:
        raise ValueError("Sanity-check generation produced no usable parts")

    item_id = practice.upsert_item(
        topic_id=f["topic_id"], kind="sanity_check", formula_id=formula_id,
        prompt_md=f"Sanity check: {f['name']}", payload={"parts": parts, "intro_md": f"For $${f['latex']}$$"},
        model=model,
    )
    return practice.get_item(item_id)
