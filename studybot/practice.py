"""Shared engine for active-practice items.

One lifecycle serves all three kinds (derivation walkthroughs, misconception
cards, sanity-check drills):

    generate-and-cache content  →  attempt  →  SM-2 schedule  →  surface when due

The pure SM-2 functions in `srs.py` are reused unchanged. Practice items carry
their OWN schedule row (`practice_schedule`) so derivation/drill recall is tracked
independently of the question-driven topic `mastery`. Kind-specific *generation*
(prompts, schemas) lives in the feature modules (`derive.py`, `drills.py`); this
module is the storage + scheduling substrate they share.
"""
from __future__ import annotations

import json
from typing import Any

from .db import connect
from .srs import next_review_iso, today_iso, update_mastery, update_sm2

KINDS = ("derivation", "misconception", "sanity_check")


def _row_to_item(row) -> dict:
    d = dict(row)
    if "payload_json" in d:
        try:
            d["payload"] = json.loads(d["payload_json"]) if d["payload_json"] else None
        except (json.JSONDecodeError, TypeError):
            d["payload"] = None
    return d


def get_item(item_id: int) -> dict | None:
    """Fetch one practice item (with parsed `payload`), or None."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM practice_items WHERE id = ?", (item_id,)).fetchone()
    return _row_to_item(row) if row else None


def find_item(kind: str, *, formula_id: int | None = None,
              source_question_id: int | None = None) -> dict | None:
    """Find a cached item by its dedup key (kind + formula + source question)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM practice_items WHERE kind = ? "
            "AND IFNULL(formula_id, -1) = IFNULL(?, -1) "
            "AND IFNULL(source_question_id, -1) = IFNULL(?, -1)",
            (kind, formula_id, source_question_id),
        ).fetchone()
    return _row_to_item(row) if row else None


def upsert_item(*, topic_id: int, kind: str, prompt_md: str | None = None,
                payload: Any = None, formula_id: int | None = None,
                source_question_id: int | None = None, model: str | None = None) -> int:
    """Find-or-create a practice item (keyed by kind + formula + source question),
    refreshing its content, and ensure it has a schedule row (due immediately).
    Returns the item id.
    """
    if kind not in KINDS:
        raise ValueError(f"Unknown practice kind {kind!r}; expected one of {KINDS}")
    payload_json = json.dumps(payload, separators=(",", ":")) if payload is not None else None
    now = today_iso()
    with connect() as conn:
        existing = conn.execute(
            "SELECT id FROM practice_items WHERE kind = ? "
            "AND IFNULL(formula_id, -1) = IFNULL(?, -1) "
            "AND IFNULL(source_question_id, -1) = IFNULL(?, -1)",
            (kind, formula_id, source_question_id),
        ).fetchone()
        if existing:
            item_id = existing["id"]
            conn.execute(
                "UPDATE practice_items SET topic_id = ?, prompt_md = ?, payload_json = ?, "
                "generated_at = ?, model = ? WHERE id = ?",
                (topic_id, prompt_md, payload_json, now, model, item_id),
            )
        else:
            cur = conn.execute(
                "INSERT INTO practice_items "
                "(topic_id, formula_id, kind, prompt_md, payload_json, source_question_id, generated_at, model) "
                "VALUES (?,?,?,?,?,?,?,?) RETURNING id",
                (topic_id, formula_id, kind, prompt_md, payload_json, source_question_id, now, model),
            )
            item_id = cur.fetchone()["id"]
        # New items are due now (next_review = today). INSERT OR IGNORE keeps an
        # existing schedule (and its SM-2 progress) intact on regeneration.
        conn.execute(
            "INSERT OR IGNORE INTO practice_schedule(item_id, next_review) VALUES(?, ?)",
            (item_id, now),
        )
        conn.commit()
    return item_id


def record_practice_attempt(*, item_id: int, user_answer: str | None, score: float,
                            sm2_grade: int, hints_used: int = 0,
                            feedback: str | None = None) -> int:
    """Persist a practice attempt and advance its SM-2 schedule.

    Mirrors `grade.record_attempt` but writes to practice_* tables and updates the
    item's own schedule (not topic mastery). `score` is 0..1; `sm2_grade` is 0..5.
    """
    sm2_grade = max(0, min(5, int(sm2_grade)))
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO practice_attempts(item_id, user_answer, score, sm2_grade, hints_used, feedback) "
            "VALUES(?,?,?,?,?,?) RETURNING id",
            (item_id, user_answer, score, sm2_grade, hints_used, feedback),
        )
        attempt_id = cur.fetchone()["id"]

        sched = conn.execute(
            "SELECT ease, interval_days, repetitions, score FROM practice_schedule WHERE item_id = ?",
            (item_id,),
        ).fetchone()
        if sched is None:
            conn.execute("INSERT INTO practice_schedule(item_id) VALUES(?)", (item_id,))
            ease, interval_days, repetitions, sched_score = 2.5, 0, 0, 0.0
        else:
            ease, interval_days, repetitions, sched_score = (
                sched["ease"], sched["interval_days"], sched["repetitions"], sched["score"],
            )

        new_ease, new_interval, new_reps = update_sm2(
            ease=ease, interval_days=interval_days, repetitions=repetitions, grade=sm2_grade,
        )
        new_score = update_mastery(sched_score, sm2_grade)
        conn.execute(
            "UPDATE practice_schedule SET ease = ?, interval_days = ?, repetitions = ?, "
            "score = ?, last_reviewed = ?, next_review = ? WHERE item_id = ?",
            (new_ease, new_interval, new_reps, new_score, today_iso(), next_review_iso(new_interval), item_id),
        )
        conn.commit()
    return attempt_id


def due_items(subject_id: int, *, kinds: tuple[str, ...] | None = None, limit: int = 20) -> list[dict]:
    """Practice items for a subject whose next_review is today or earlier (most overdue first)."""
    today = today_iso()
    params: list[Any] = [subject_id, today]
    kind_clause = ""
    if kinds:
        kind_clause = " AND pi.kind IN (%s)" % ",".join("?" for _ in kinds)
        params.extend(kinds)
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(
            f"""
            SELECT pi.*, ps.next_review, ps.repetitions, ps.score AS sched_score,
                   t.title AS topic_title, t.code AS topic_code
            FROM practice_items pi
            JOIN practice_schedule ps ON ps.item_id = pi.id
            JOIN topics t ON t.id = pi.topic_id
            WHERE t.subject_id = ?
              AND (ps.next_review IS NULL OR ps.next_review <= ?){kind_clause}
            ORDER BY (ps.next_review IS NULL) DESC, ps.next_review ASC
            LIMIT ?
            """,
            params,
        ).fetchall()
    return [_row_to_item(r) for r in rows]


def counts_by_kind(subject_id: int) -> dict[str, dict[str, int]]:
    """Per-kind totals and due counts for the Roadmap readout."""
    today = today_iso()
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT pi.kind,
                   COUNT(*) AS total,
                   SUM(CASE WHEN ps.next_review IS NULL OR ps.next_review <= ? THEN 1 ELSE 0 END) AS due
            FROM practice_items pi
            JOIN topics t ON t.id = pi.topic_id
            LEFT JOIN practice_schedule ps ON ps.item_id = pi.id
            WHERE t.subject_id = ?
            GROUP BY pi.kind
            """,
            (today, subject_id),
        ).fetchall()
    return {r["kind"]: {"total": r["total"], "due": r["due"] or 0} for r in rows}
