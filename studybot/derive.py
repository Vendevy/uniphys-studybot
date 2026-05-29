"""Derivation Trainer — the "Derive it" button on every formula.

For a given formula we generate (once, cached as a `practice_items` row of kind
'derivation') a step-by-step derivation: an ordered list of steps, each with the
instruction the student sees, the expected result, a nudge, and a rationale. The
student works one step at a time; each step is graded HYBRID — SymPy when the step
is an equation/expression, falling back to a short LLM reasoning grade when SymPy
can't decide (prose justifications, unparseable input).

Generation routes through the shared cost-disciplined dispatch (Claude CLI by
default); scheduling/recall reuses `practice.py` + `srs.py`.
"""
from __future__ import annotations

from typing import Any

from . import practice, symbolic
from .db import connect
from .grade import _baseline_sm2  # reuse the marks-ratio -> SM-2 (0..5) mapping
from .llm_dispatch import generate_json, resolve_provider_and_model
from .logsetup import get_logger
from .schema_check import validate_required

log = get_logger(__name__)


_SYSTEM = (
    "You are a physics tutor building an INTERACTIVE step-by-step derivation exercise. "
    "Given a target formula, break its derivation into a sequence of short steps the student "
    "works through one at a time, starting from clearly stated assumptions or first principles "
    "and ending at the target formula.\n"
    "For EACH step provide:\n"
    "- prompt: the instruction/question for the student for this step. Phrase it as 'what to do "
    "next' WITHOUT giving away the resulting expression.\n"
    "- expected_latex: the resulting expression or equation for this step, as PLAIN ASCII math a "
    "computer-algebra system can parse: use ** or ^ for powers, * for multiply, / for divide, "
    "sqrt(), pi, and underscore subscripts (e.g. 'v = u + a*t', 'x = x_0 + v_0*t + a*t**2/2'). "
    "Write an equation (with '=') when the step yields one. Do NOT wrap it in $...$.\n"
    "- hint: a single short nudge toward this step.\n"
    "- rationale_md: one or two sentences explaining the physics/maths behind the step "
    "(KaTeX $...$ allowed here).\n"
    "Keep each step to ONE conceptual move; aim for 4-8 steps. The final step's expected_latex "
    "must be the target formula itself."
)

_DERIVATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "goal_latex": {"type": "string"},
        "assumptions_md": {"type": "string"},
        "steps": {
            "type": "array",
            "minItems": 2,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "prompt": {"type": "string"},
                    "expected_latex": {"type": "string"},
                    "hint": {"type": "string"},
                    "rationale_md": {"type": "string"},
                },
                "required": ["prompt", "expected_latex"],
            },
        },
    },
    "required": ["goal_latex", "steps"],
}


# ---------- generation ----------

def _formula_context(formula_id: int) -> dict:
    """Pull the formula + its topic/lesson context for grounding the derivation."""
    with connect() as conn:
        f = conn.execute(
            "SELECT id, topic_id, name, latex, vars_json FROM formulas WHERE id = ?",
            (formula_id,),
        ).fetchone()
        if not f:
            raise ValueError(f"Formula {formula_id} not found")
        topic = conn.execute(
            "SELECT id, title, code FROM topics WHERE id = ?", (f["topic_id"],),
        ).fetchone()
        lesson = conn.execute(
            "SELECT concept_md FROM lessons WHERE topic_id = ?", (f["topic_id"],),
        ).fetchone()
    return {
        "formula_id": f["id"],
        "topic_id": f["topic_id"],
        "name": f["name"],
        "latex": f["latex"],
        "vars_json": f["vars_json"] or "{}",
        "topic_title": topic["title"] if topic else "",
        "concept_md": (lesson["concept_md"] if lesson else "") or "",
    }


def _build_user_text(ctx: dict) -> str:
    lines = [
        f"Target formula: {ctx['name']}",
        f"Formula (LaTeX): {ctx['latex']}",
        f"Topic: {ctx['topic_title']}",
        f"Variables: {ctx['vars_json']}",
    ]
    concept = ctx.get("concept_md") or ""
    if concept:
        lines.append(f"Background (from the lesson):\n{concept[:1500]}")
    lines.append("")
    lines.append("Produce the step-by-step derivation per the schema.")
    return "\n".join(lines)


def get_or_generate(formula_id: int, *, force: bool = False) -> dict:
    """Return the cached derivation item for a formula, generating it if needed."""
    if not force:
        existing = practice.find_item("derivation", formula_id=formula_id)
        if existing and existing.get("payload"):
            return existing

    ctx = _formula_context(formula_id)
    provider, model = resolve_provider_and_model(None)
    log.debug("derive.generate formula=%s provider=%s model=%s", formula_id, provider, model)
    raw = generate_json(
        system=_SYSTEM, user_text=_build_user_text(ctx), schema=_DERIVATION_SCHEMA, model=model,
    )
    data = validate_required(raw, _DERIVATION_SCHEMA, where="derivation generation")

    # Normalise steps; drop any missing the two required fields.
    steps = []
    for s in data.get("steps", []):
        prompt = (s.get("prompt") or "").strip()
        expected = (s.get("expected_latex") or "").strip()
        if not prompt or not expected:
            continue
        steps.append({
            "prompt": prompt,
            "expected_latex": expected,
            "hint": (s.get("hint") or "").strip(),
            "rationale_md": (s.get("rationale_md") or "").strip(),
        })
    if len(steps) < 2:
        raise ValueError("Derivation generation produced too few usable steps")

    payload = {
        "goal_latex": (data.get("goal_latex") or ctx["latex"]).strip(),
        "assumptions_md": (data.get("assumptions_md") or "").strip(),
        "steps": steps,
    }
    item_id = practice.upsert_item(
        topic_id=ctx["topic_id"], kind="derivation", formula_id=formula_id,
        prompt_md=f"Derive: {ctx['name']}", payload=payload, model=model,
    )
    return practice.get_item(item_id)


# ---------- client-facing views (no answer leakage) ----------

def public_view(item: dict) -> dict:
    """The data sent to the browser to start a session — WITHOUT expected answers/hints."""
    payload = item.get("payload") or {}
    steps = payload.get("steps", [])
    return {
        "item_id": item["id"],
        "name": (item.get("prompt_md") or "").removeprefix("Derive: "),
        "goal_latex": payload.get("goal_latex", ""),
        "assumptions_md": payload.get("assumptions_md", ""),
        "n_steps": len(steps),
        "steps": [{"index": i, "prompt": s["prompt"]} for i, s in enumerate(steps)],
    }


def _step(item: dict, step_index: int) -> dict | None:
    steps = (item.get("payload") or {}).get("steps", [])
    if 0 <= step_index < len(steps):
        return steps[step_index]
    return None


def hint(item: dict, step_index: int, level: int) -> dict:
    """Laddered hint: 1 = nudge, 2 = rationale, 3 = reveal the expected step."""
    step = _step(item, step_index)
    if step is None:
        return {"ok": False, "error": "step out of range"}
    level = max(1, min(3, int(level)))
    if level == 1:
        text = step.get("hint") or "Think about which principle or definition applies here."
    elif level == 2:
        text = step.get("rationale_md") or step.get("hint") or "Apply the relevant relation and simplify."
    else:
        text = f"The expected step is: $${step['expected_latex']}$$"
    return {"ok": True, "level": level, "hint": text}


# ---------- step grading (hybrid) ----------

_STEP_GRADE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"correct": {"type": "boolean"}, "feedback": {"type": "string"}},
    "required": ["correct", "feedback"],
}

_STEP_GRADE_SYSTEM = (
    "You grade ONE step of a physics derivation. Decide whether the student's submission is a "
    "correct expression of THIS step — accept any mathematically equivalent form or a valid "
    "equivalent statement of the same physical/most-simplified idea. Be strict about correctness "
    "but lenient about notation and phrasing. Return JSON {correct: bool, feedback: <one short sentence>}."
)


def grade_step(item: dict, step_index: int, student_input: str) -> dict:
    """Grade one derivation step. Returns {correct, method, feedback, expected_latex, rationale_md}."""
    step = _step(item, step_index)
    if step is None:
        return {"correct": False, "method": "error", "feedback": "Step out of range.",
                "expected_latex": "", "rationale_md": ""}
    expected = step["expected_latex"]
    student = (student_input or "").strip()
    reveal = {"expected_latex": expected, "rationale_md": step.get("rationale_md", "")}

    if not student:
        return {"correct": False, "method": "empty", "feedback": "No answer entered.", **reveal}

    # Only a TRUE symbolic verdict short-circuits (cheap, deterministic accept). A FALSE
    # verdict is often a false-negative — the student used a different symbol name (F vs
    # F_s) or a rearrangement the simplifier didn't crack — so we defer FALSE *and* the
    # inconclusive None to the LLM, giving it the expected step as the reference.
    if symbolic.equivalent(student, expected) is True:
        return {"correct": True, "method": "symbolic",
                "feedback": "Correct — algebraically equivalent to the expected step.", **reveal}

    payload = item.get("payload") or {}
    user_text = (
        f"Derivation goal: {payload.get('goal_latex', '')}\n"
        f"Step instruction: {step['prompt']}\n"
        f"Expected result of this step: {expected}\n"
        f"Student's submission: {student}\n"
    )
    try:
        raw = generate_json(system=_STEP_GRADE_SYSTEM, user_text=user_text, schema=_STEP_GRADE_SCHEMA)
        res = validate_required(raw, _STEP_GRADE_SCHEMA, where="derivation step grade")
        return {"correct": bool(res.get("correct")), "method": "llm",
                "feedback": res.get("feedback") or "", **reveal}
    except Exception as e:
        log.warning("step LLM grade failed: %s", e)
        # LLM unavailable — fall back to the symbolic verdict so we never crash.
        sym = symbolic.equivalent(student, expected)
        return {"correct": bool(sym),
                "method": "symbolic" if sym is not None else "unavailable",
                "feedback": ("Algebraically equivalent." if sym
                             else "Couldn't auto-check; compare with the expected step below."),
                **reveal}


# ---------- completion ----------

def record_completion(item_id: int, *, correct: int, total: int, hints_used: int) -> dict:
    """Record a finished derivation attempt and advance its SM-2 schedule."""
    total = max(1, int(total))
    correct = max(0, min(total, int(correct)))
    score = correct / total
    sm2 = _baseline_sm2(correct, total)
    # Heavy hint use caps the grade — you didn't recall it unaided.
    if hints_used >= total:
        sm2 = min(sm2, 2)
    attempt_id = practice.record_practice_attempt(
        item_id=item_id, user_answer=None, score=score, sm2_grade=sm2, hints_used=hints_used,
        feedback=f"{correct}/{total} steps correct, {hints_used} hints used",
    )
    with connect() as conn:
        sched = conn.execute(
            "SELECT next_review FROM practice_schedule WHERE item_id = ?", (item_id,),
        ).fetchone()
    return {
        "attempt_id": attempt_id,
        "score": round(score, 3),
        "sm2_grade": sm2,
        "next_review": sched["next_review"] if sched else None,
    }
