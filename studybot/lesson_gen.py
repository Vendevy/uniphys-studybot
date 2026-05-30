"""LLM-backed lesson generator for the Learn tab.

A "lesson" is a compact teaching artefact per topic with 5 sections:
- concept_md       : ~250 word plain-English explanation
- equations_json   : list of {name, latex, vars: {sym: meaning}}
- worked_examples_md : 1-2 fully worked examples (KaTeX-enabled)
- pitfalls_md      : bullet list of common mistakes
- intuition_md     : a short analogy or mental model

The whole lesson is generated in ONE Claude CLI call (cheaper than five) and
cached in `lessons` keyed by topic_id forever. Re-generation overwrites.

Cost discipline (see [[feedback-llm-provider]]):
- Routes through `llm_claude_cli` (subscription, not API).
- Prompt is intentionally compact: title + parent module + parsed refs +
  truncated content. No sibling topics, no tree dump.
- Each generation triggers a side-effect upsert into `formulas` so the Formula
  Sheet builds itself as you learn.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any

from .db import connect
from .llm_dispatch import dispatch_json, resolve_provider_and_model
from .logsetup import get_logger

log = get_logger(__name__)

# Target ~700 input tokens / lesson by trimming verbose fields.
_CONTENT_TRUNCATE_CHARS = 4000


# Locate this block in your script and update the text:
_SYSTEM = (
    "You write advanced, highly detailed university-physics lesson cards for a self-study app. "
    "Style: rigorous, mathematically precise, analytical, and uncompromising. "
    "Math must use KaTeX-compatible LaTeX inside $...$ for inline and $$...$$ for display. "
    "Use US English. Do not invent references or page numbers. "
    "The concept section must thoroughly explain the theoretical framework, derivation context, "
    "and limits of applicability (aim for ~400-500 words). "
    "Each equation must include its standard name, its LaTeX form, and a comprehensive list "
    "of its variables (each as a symbol with its meaning, including units and physical interpretations). "
    "Provide exactly two worked examples, each an advanced, multi-step problem showcasing complex "
    "algebraic manipulation or calculus integration steps. "
    "Pitfalls and intuition should focus on subtle, high-level conceptual misunderstandings."
)


_LESSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "concept_md": {"type": "string"},
        "equations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "latex": {"type": "string"},
                    # A list of {symbol, meaning} pairs rather than a free-form map:
                    # Anthropic structured outputs reject `additionalProperties: <schema>`.
                    # Normalized back to a {symbol: meaning} dict in _upsert_lesson.
                    "vars": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "symbol": {"type": "string"},
                                "meaning": {"type": "string"},
                            },
                            "required": ["symbol", "meaning"],
                        },
                    },
                },
                "required": ["name", "latex"],
            },
        },
        # Force exactly 2 distinct worked example objects
        "worked_examples": {
            "type": "array",
            "minItems": 2,
            "maxItems": 2,
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "problem": {"type": "string"},
                    "solution_steps_md": {"type": "string"}
                },
                "required": ["title", "problem", "solution_steps_md"]
            }
        },
        "pitfalls_md": {"type": "string"},
        "intuition_md": {"type": "string"},
    },
    "required": ["concept_md", "equations", "worked_examples", "pitfalls_md", "intuition_md"],
}


def _topic_payload(conn: sqlite3.Connection, topic_id: int) -> dict:
    """Read just enough about a topic to write a good lesson, no more."""
    row = conn.execute(
        "SELECT id, code, title, parent_id, content FROM topics WHERE id = ?",
        (topic_id,),
    ).fetchone()
    if not row:
        raise ValueError(f"Topic {topic_id} not found")
    parent_title = None
    if row["parent_id"]:
        p = conn.execute(
            "SELECT title FROM topics WHERE id = ?", (row["parent_id"],),
        ).fetchone()
        if p:
            parent_title = p["title"]
    content = (row["content"] or "")[:_CONTENT_TRUNCATE_CHARS]
    return {
        "id": row["id"],
        "code": row["code"],
        "title": row["title"],
        "parent_title": parent_title,
        "content": content,
    }


def _build_user_text(topic: dict, grounding_md: str = "") -> str:
    lines = [
        f"Topic: {topic['title']}",
        f"Code: {topic['code']}",
    ]
    if topic.get("parent_title"):
        lines.append(f"Module: {topic['parent_title']}")
    if topic.get("content"):
        lines.append(f"Spec/references: {topic['content']}")
    if grounding_md:
        lines.append("")
        lines.append(
            "SOURCE MATERIAL from the student's own textbooks (each block is tagged "
            "[Book · p.N]). Ground your explanation, equations, notation and worked "
            "examples in this material wherever it is relevant — match its conventions "
            "and rigor. Do NOT add inline citations or page numbers in your prose; the "
            "app records the sources separately. If the material doesn't cover part of "
            "the topic, fall back to standard physics."
        )
        lines.append("")
        lines.append(grounding_md)
    lines.append("")
    lines.append("Write a lesson card with the five sections defined in the schema.")
    return "\n".join(lines)


def _vars_to_map(vars_val: Any) -> dict:
    """Equation vars come back as [{symbol, meaning}, ...] (Anthropic-portable shape);
    legacy lessons / other providers may still return a {symbol: meaning} map. Normalize
    either to a map so equations_json, the formulas table, and the UI all stay unchanged."""
    if isinstance(vars_val, dict):
        return vars_val
    out: dict = {}
    if isinstance(vars_val, list):
        for v in vars_val:
            if isinstance(v, dict):
                sym = (v.get("symbol") or v.get("name") or "").strip()
                if sym:
                    out[sym] = v.get("meaning") or v.get("description") or ""
    return out


def _upsert_lesson(conn: sqlite3.Connection, topic_id: int, data: dict, model: str,
                   sources: list | None = None) -> None:
    for eq in data.get("equations", []):
        if isinstance(eq, dict):
            eq["vars"] = _vars_to_map(eq.get("vars"))
    equations_json = json.dumps(data.get("equations", []), separators=(",", ":"))
    sources_json = json.dumps(sources or [], separators=(",", ":"))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    
    # --- ADD THIS HELPER BLOCK TO MAP THE NEW LLM SCHEMA TO THE OLD DB COLUMNS ---
    # If the LLM returned the new array structure, convert it to markdown text
    if "worked_examples" in data and isinstance(data["worked_examples"], list):
        examples_list = data["worked_examples"]
        formatted_examples_md = ""
        for idx, ex in enumerate(examples_list, 1):
            formatted_examples_md += f"### Example {idx}: {ex.get('title', 'Problem Walkthrough')}\n\n"
            formatted_examples_md += f"**Problem:**\n{ex.get('problem', '')}\n\n"
            formatted_examples_md += f"**Solution:**\n{ex.get('solution_steps_md', '')}\n\n"
            if idx < len(examples_list):
                formatted_examples_md += "---\n\n"
        worked_examples_field = formatted_examples_md
    else:
        # Fallback to standard string behavior if format ever shifts
        worked_examples_field = str(data.get("worked_examples_md") or "")
    # ----------------------------------------------------------------------------

    conn.execute(
        """
        INSERT INTO lessons (topic_id, concept_md, equations_json, worked_examples_md,
                             pitfalls_md, intuition_md, generated_at, model, sources_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id) DO UPDATE SET
            concept_md = excluded.concept_md,
            equations_json = excluded.equations_json,
            worked_examples_md = excluded.worked_examples_md,
            pitfalls_md = excluded.pitfalls_md,
            intuition_md = excluded.intuition_md,
            generated_at = excluded.generated_at,
            model = excluded.model,
            sources_json = excluded.sources_json
        """,
        (
            topic_id,
            data.get("concept_md", ""),
            equations_json,
            worked_examples_field,  # <-- Pass our unified markdown string here
            data.get("pitfalls_md", ""),
            data.get("intuition_md", ""),
            now,
            model,
            sources_json,
        ),
    )
    # Clear & re-insert formulas for this topic (cheap; equations rarely > ~10)
    conn.execute("DELETE FROM formulas WHERE topic_id = ?", (topic_id,))
    for eq in data.get("equations", []):
        name = (eq.get("name") or "").strip()
        latex = (eq.get("latex") or "").strip()
        if not name or not latex:
            continue
        vars_json = json.dumps(eq.get("vars") or {}, separators=(",", ":"))
        try:
            conn.execute(
                "INSERT INTO formulas (topic_id, name, latex, vars_json) VALUES (?, ?, ?, ?)",
                (topic_id, name, latex, vars_json),
            )
        except sqlite3.IntegrityError:
            # Duplicate (topic_id, name) — update in place
            conn.execute(
                "UPDATE formulas SET latex = ?, vars_json = ? WHERE topic_id = ? AND name = ?",
                (latex, vars_json, topic_id, name),
            )


def get_lesson(topic_id: int) -> dict | None:
    """Return the cached lesson for a topic, or None if not yet generated."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM lessons WHERE topic_id = ?", (topic_id,),
        ).fetchone()
    if not row:
        return None
    # sources_json may be absent on lessons written before grounding existed.
    try:
        sources = json.loads(row["sources_json"] or "[]")
    except (KeyError, IndexError, TypeError):
        sources = []
    return {
        "topic_id": row["topic_id"],
        "concept_md": row["concept_md"] or "",
        "equations": json.loads(row["equations_json"] or "[]"),
        "worked_examples_md": row["worked_examples_md"] or "",
        "pitfalls_md": row["pitfalls_md"] or "",
        "intuition_md": row["intuition_md"] or "",
        "generated_at": row["generated_at"],
        "model": row["model"],
        "sources": sources,
    }


def generate_lesson(topic_id: int, *, model: str | None = None, force: bool = False,
                    grounded: bool = False) -> dict:
    """Generate (or regenerate) a lesson for a topic; write to DB; return the lesson dict.

    If a lesson already exists and force=False, returns the cached lesson without
    calling the LLM.

    When grounded=True, relevant excerpts from the student's own parsed textbook PDFs
    are retrieved and woven into the prompt, and the source citations are stored on
    the lesson. Falls back to an ungrounded lesson if nothing is parsed/relevant yet.
    """
    if not force:
        existing = get_lesson(topic_id)
        if existing:
            return existing

    provider, use_model = resolve_provider_and_model(model)
    log.debug("lesson_gen topic=%s provider=%s model=%s grounded=%s",
              topic_id, provider, use_model, grounded)

    with connect() as conn:
        topic = _topic_payload(conn, topic_id)

    grounding_md, sources = "", []
    if grounded:
        try:
            from . import grounding as _grounding
            gr = _grounding.retrieve_grounding(topic_id)
            grounding_md, sources = gr.get("markdown", ""), gr.get("sources", [])
        except Exception as e:  # grounding must never block lesson generation
            log.warning("grounding retrieval failed for topic %s: %s", topic_id, e)

    user_text = _build_user_text(topic, grounding_md)
    raw = dispatch_json(
        provider=provider,
        model=use_model,
        system=_SYSTEM,
        user_text=user_text,
        schema=_LESSON_SCHEMA,
    )

    # Light defensive normalization inside generate_lesson()
    data = {
        "concept_md": str(raw.get("concept_md") or ""),
        "equations": list(raw.get("equations") or []),
        "worked_examples": list(raw.get("worked_examples") or []),  # <-- Add this line
        "worked_examples_md": str(raw.get("worked_examples_md") or ""), # Keep for legacy fallback
        "pitfalls_md": str(raw.get("pitfalls_md") or ""),
        "intuition_md": str(raw.get("intuition_md") or ""),
    }

    with connect() as conn:
        _upsert_lesson(conn, topic_id, data, use_model, sources=sources)
        conn.commit()

    return get_lesson(topic_id)
