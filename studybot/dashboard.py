"""Local web dashboard for PhysicsBot progress tracking.

Usage:
    python -m studybot dashboard          # opens http://localhost:5070
    python -m studybot dashboard --port 8080
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config
from .db import connect, init_db
from concurrent.futures import ThreadPoolExecutor

from .daily import build_session, build_mock_session
from .grade import grade_answer, grade_answer_stream, record_attempt
from .study_html import STUDY_HTML
from . import notebook_html

# In-memory progress state for streaming session-build status.
# Keyed by build_id; each entry is {"events": [...], "done": bool, "session_id": int|None, "error": str|None}
_BUILDS: dict[str, dict] = {}
_BUILDS_LOCK = threading.Lock()

# Module credits live in the topic-tree JSON (not the DB). Cache {code: credits}
# so the roadmap planner can derive study hours as credits × 10 × intensity.
_CREDITS_CACHE: dict[str, float] | None = None


def _uniphys_credits() -> dict[str, float]:
    global _CREDITS_CACHE
    if _CREDITS_CACHE is None:
        try:
            with open(config.UNIPHYS_TREE) as f:
                tree = json.load(f)
            _CREDITS_CACHE = {m["code"]: m.get("credits") for m in tree.get("modules", [])}
        except Exception:
            _CREDITS_CACHE = {}
    return _CREDITS_CACHE


def _parse_time_spent(v) -> int | None:
    if v is None:
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    if n < 0 or n > 24 * 3600:
        return None
    return n


def _format_time(seconds: int | None) -> str:
    if seconds is None or seconds < 0:
        return "—"
    if seconds < 60:
        return f"{seconds}s"
    m, s = divmod(seconds, 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"

PORT = 5070

# Cap PDF uploads so a stray/huge file can't be read wholesale into memory.
MAX_UPLOAD_BYTES = 200 * 1024 * 1024  # 200 MB


def _get_subjects() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, name, board FROM subjects ORDER BY id"
        ).fetchall()
        subjects = []
        for r in rows:
            d = dict(r)
            n_papers = conn.execute(
                "SELECT COUNT(*) AS n FROM papers WHERE subject_id = ?", (r["id"],)
            ).fetchone()["n"]
            d["has_papers"] = n_papers > 0
            subjects.append(d)
        return subjects


def _get_subject_stats(conn: sqlite3.Connection, subject_id: int) -> dict:
    leaf_total = conn.execute(
        "SELECT COUNT(*) AS n FROM topics WHERE subject_id=? AND COALESCE(content,'')!=''",
        (subject_id,),
    ).fetchone()["n"]

    attempted = conn.execute(
        """
        SELECT COUNT(DISTINCT m.topic_id) AS n
        FROM mastery m JOIN topics t ON t.id = m.topic_id
        WHERE t.subject_id = ? AND m.last_reviewed IS NOT NULL
        """,
        (subject_id,),
    ).fetchone()["n"]

    avg_score = conn.execute(
        """
        SELECT AVG(m.score) AS s
        FROM mastery m JOIN topics t ON t.id = m.topic_id
        WHERE t.subject_id = ? AND COALESCE(t.content,'')!=''
        """,
        (subject_id,),
    ).fetchone()["s"] or 0.0

    total_questions = conn.execute(
        "SELECT COUNT(*) AS n FROM questions WHERE subject_id = ?",
        (subject_id,),
    ).fetchone()["n"]

    attempts = conn.execute(
        """
        SELECT COUNT(*) AS n, SUM(a.marks_awarded) AS marks, SUM(a.total_marks) AS total
        FROM attempts a JOIN questions q ON q.id = a.question_id
        WHERE q.subject_id = ?
        """,
        (subject_id,),
    ).fetchone()
    attempt_count = attempts["n"] or 0
    accuracy = (attempts["marks"] or 0) / (attempts["total"] or 1) * 100 if attempts["total"] else 0.0

    return {
        "leaf_total": leaf_total,
        "attempted": attempted,
        "coverage_pct": round(100 * attempted / leaf_total, 1) if leaf_total else 0.0,
        "avg_mastery": avg_score,
        "avg_mastery_pct": round(avg_score * 100, 1),
        "total_questions": total_questions,
        "attempt_count": attempt_count,
        "accuracy": round(accuracy, 1),
    }


def _get_topic_tree(conn: sqlite3.Connection, subject_id: int) -> list[dict]:
    """Return a nested list of modules -> submodules -> groups -> leaf topics with mastery."""
    rows = conn.execute(
        """
        SELECT t.id, t.code, t.title, t.depth, t.parent_id, t.content,
               COALESCE(m.score, 0.0) AS score, m.last_reviewed
        FROM topics t
        LEFT JOIN mastery m ON m.topic_id = t.id
        WHERE t.subject_id = ?
        ORDER BY t.code
        """,
        (subject_id,),
    ).fetchall()

    by_id = {}
    for r in rows:
        node = dict(r)
        node["children"] = []
        by_id[node["id"]] = node

    roots = []
    for node in by_id.values():
        pid = node["parent_id"]
        if pid is None:
            roots.append(node)
        else:
            by_id[pid]["children"].append(node)

    return roots


def _parse_textbook_refs(content: str | None) -> dict:
    """Parse textbook references from topic content string."""
    refs = {"hrk": None, "feynman": None, "riley": None, "sadri": None, "boas": None, "other": None, "mode": None}
    if not content:
        return refs
    parts = content.split(" | ")
    for part in parts:
        part = part.strip()
        if part.startswith("HRK ch."):
            refs["hrk"] = part.replace("HRK ch.", "").strip()
        elif part.startswith("Feynman"):
            refs["feynman"] = part.replace("Feynman", "").strip()
        elif part.startswith("Ref:"):
            ref_text = part.replace("Ref:", "").strip()
            if "Riley" in ref_text:
                refs["riley"] = ref_text.replace("Riley", "").strip()
            elif "Sadri" in ref_text:
                refs["sadri"] = ref_text.replace("Sadri", "").strip()
            elif "Boas" in ref_text:
                refs["boas"] = ref_text.replace("Boas", "").strip()
            else:
                refs["other"] = ref_text
        elif part.startswith("Mode:"):
            refs["mode"] = part.replace("Mode:", "").strip()
    return refs


def _feynman_url(feynman_ref: str | None, topic_title: str | None = None) -> str | None:
    """Convert Feynman reference to a canonical chapter URL.

    Uses the parsed Vol I/II/III TOC HTMLs (see `studybot/feynman_toc.py`) so the
    chapter number is always zero-padded correctly (`I_08.html`, not `I_8.html`).

    When `feynman_ref` is present but unparseable (typo, weird format) and a
    `topic_title` is supplied, falls back to a Google site-search link so the
    badge is still useful. Returns None when `feynman_ref` is empty/None — those
    topics are intentionally unmapped (e.g. photoelectric effect) and a dead
    search beats an unclickable promise.
    """
    from . import feynman_toc

    url = feynman_toc.ref_to_url(feynman_ref)
    if url:
        return url
    if feynman_ref and feynman_ref.strip() and topic_title:
        return feynman_toc.search_fallback_url(topic_title)
    return None


def _compute_group_avg(node: dict) -> float:
    """Recursively compute average mastery for a node based on leaf descendants."""
    if not node.get("children"):
        return node.get("score", 0.0) or 0.0
    scores = []
    for child in node["children"]:
        scores.append(_compute_group_avg(child))
    return sum(scores) / len(scores) if scores else 0.0


def _count_leaves(node: dict) -> int:
    if not node.get("children"):
        return 1
    return sum(_count_leaves(c) for c in node["children"])


def _count_attempted(node: dict) -> int:
    if not node.get("children"):
        return 1 if node.get("last_reviewed") else 0
    return sum(_count_attempted(c) for c in node["children"])


def _unfinished_session(conn: sqlite3.Connection, subject_id: int) -> dict | None:
    """Return the most recent unfinished session for a subject, with progress counts."""
    row = conn.execute(
        """
        SELECT s.id,
               (SELECT COUNT(*) FROM session_questions WHERE session_id = s.id) AS total,
               (SELECT COUNT(*) FROM session_questions
                WHERE session_id = s.id AND attempt_id IS NOT NULL) AS done
        FROM sessions s
        WHERE s.subject_id = ? AND s.completed_at IS NULL
        ORDER BY s.started_at DESC
        LIMIT 1
        """,
        (subject_id,),
    ).fetchone()
    if not row or row["total"] == 0:
        return None
    return {"id": row["id"], "total": row["total"], "done": row["done"]}


def _get_recent_attempts(conn: sqlite3.Connection, subject_id: int, limit: int = 15) -> list[dict]:
    rows = conn.execute(
        """
        SELECT a.id, a.answered_at, a.user_answer, a.marks_awarded, a.total_marks,
               a.sm2_grade, a.feedback, a.time_spent_seconds,
               q.id AS qid, q.text AS question_text,
               q.qnum, q.source, q.marks AS q_marks,
               GROUP_CONCAT(t.code || ' ' || t.title, ' | ') AS topics
        FROM attempts a
        JOIN questions q ON q.id = a.question_id
        LEFT JOIN question_topics qt ON qt.question_id = q.id
        LEFT JOIN topics t ON t.id = qt.topic_id
        WHERE q.subject_id = ?
        GROUP BY a.id
        ORDER BY a.answered_at DESC
        LIMIT ?
        """,
        (subject_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def _sm2_label(grade: int) -> str:
    labels = {5: "Perfect", 4: "Easy", 3: "Correct", 2: "Hard", 1: "Forgot", 0: "Blackout"}
    return labels.get(grade, "Unknown")


def _build_html(subject_id: int | None = None) -> str:
    subjects = _get_subjects()
    if not subjects:
        return _error_html("No subjects found. Run `python -m studybot init` and `extract-spec` first.")

    if subject_id is None:
        subject_id = subjects[0]["id"]

    subject = next((s for s in subjects if s["id"] == subject_id), subjects[0])

    with connect() as conn:
        stats = _get_subject_stats(conn, subject_id)
        tree = _get_topic_tree(conn, subject_id)
        recent = _get_recent_attempts(conn, subject_id)
        unfinished = _unfinished_session(conn, subject_id)

    # Pre-compute averages for all nodes
    for node in tree:
        _compute_group_avg(node)

    overall = stats["avg_mastery_pct"]
    if overall >= 70:
        overall_color = "#22c55e"
    elif overall >= 40:
        overall_color = "#eab308"
    else:
        overall_color = "#a1a1aa"

    # Subject selector
    subject_options = ""
    for s in subjects:
        selected = " selected" if s["id"] == subject_id else ""
        subject_options += f'<option value="{s["id"]}"{selected}>{s["name"]}</option>'

    # Build topic tree HTML
    def render_node(node: dict, level: int) -> str:
        avg = (node.get("score", 0.0) or 0.0) * 100 if not node.get("children") else _compute_group_avg(node) * 100
        title = node["title"]
        code = node["code"]
        leaves = _count_leaves(node)
        tested = _count_attempted(node)

        if level == 0:
            return f"""
            <div class="paper-section">
                <div class="paper-header">
                    <div class="paper-header-left">
                        <h3 class="paper-title">{code} {title}</h3>
                        <span class="paper-meta">{tested}/{leaves} topics attempted</span>
                    </div>
                    <span class="paper-avg">{avg:.1f}%</span>
                </div>
                <div class="progress-bar-track">
                    <div class="progress-bar-fill" style="width: {avg:.1f}%"></div>
                </div>
                <div class="module-children">
                    {''.join(render_node(c, level + 1) for c in node.get("children", []))}
                </div>
            </div>
            """
        elif level == 1:
            return f"""
            <div class="module">
                <div class="module-header">
                    <h4 class="module-title">{code} {title}</h4>
                    <span class="module-avg">{avg:.1f}%</span>
                </div>
                <div class="progress-bar-track thin">
                    <div class="progress-bar-fill" style="width: {avg:.1f}%"></div>
                </div>
                <div class="module-children">
                    {''.join(render_node(c, level + 1) for c in node.get("children", []))}
                </div>
            </div>
            """
        elif level == 2:
            if not node.get("children"):
                leaf_avg = (node.get("score", 0.0) or 0.0) * 100
                if leaf_avg >= 70:
                    color = "#22c55e"
                elif leaf_avg >= 30:
                    color = "#eab308"
                elif leaf_avg > 0:
                    color = "#ef4444"
                else:
                    color = "#3f3f46"
                reviewed = "reviewed" if node.get("last_reviewed") else "unreviewed"
                refs = _parse_textbook_refs(node.get("content"))
                feynman_url = _feynman_url(refs.get("feynman"), node.get("title"))
                ref_badges = ""
                if refs.get("hrk"):
                    ref_badges += f'<span class="ref-badge" title="Halliday, Resnick & Krane ch. {refs["hrk"]}">HRK {refs["hrk"]}</span>'
                if feynman_url:
                    ref_badges += f'<a href="{feynman_url}" target="_blank" class="ref-badge ref-link" title="Feynman Lectures {refs["feynman"]}">Feynman {refs["feynman"]}</a>'
                elif refs.get("feynman"):
                    ref_badges += f'<span class="ref-badge" title="Feynman Lectures {refs["feynman"]}">Feynman {refs["feynman"]}</span>'
                if refs.get("riley"):
                    ref_badges += f'<span class="ref-badge" title="Riley, Hobson & Bence {refs["riley"]}">Riley {refs["riley"]}</span>'
                if refs.get("sadri"):
                    ref_badges += f'<span class="ref-badge" title="Sadri & Hassani {refs["sadri"]}">Sadri {refs["sadri"]}</span>'
                if refs.get("boas"):
                    ref_badges += f'<span class="ref-badge" title="Boas {refs["boas"]}">Boas {refs["boas"]}</span>'
                if refs.get("other"):
                    ref_badges += f'<span class="ref-badge" title="{refs["other"]}">{refs["other"]}</span>'
                mode_badge = ""
                if refs.get("mode"):
                    mode_colors = {"computational": "#6366f1", "conceptual": "#a855f7", "code": "#06b6d4"}
                    mode_color = mode_colors.get(refs["mode"], "#52525b")
                    mode_badge = f'<span class="mode-badge" style="color:{mode_color};border-color:{mode_color}">{refs["mode"]}</span>'
                return f"""
                    <div class="topic-chip" style="border-left-color: {color}">
                        <div class="topic-chip-main">
                            <span class="topic-name">{node['code']} {node['title']}</span>
                            <span class="topic-meta">{leaf_avg:.0f}%</span>
                        </div>
                        <div class="topic-chip-refs">{ref_badges}{mode_badge}</div>
                    </div>
                """
            chips = ""
            for leaf in node.get("children", []):
                leaf_avg = (leaf.get("score", 0.0) or 0.0) * 100
                if leaf_avg >= 70:
                    color = "#22c55e"
                elif leaf_avg >= 30:
                    color = "#eab308"
                elif leaf_avg > 0:
                    color = "#ef4444"
                else:
                    color = "#3f3f46"
                reviewed = "reviewed" if leaf.get("last_reviewed") else "unreviewed"
                refs = _parse_textbook_refs(leaf.get("content"))
                feynman_url = _feynman_url(refs.get("feynman"), leaf.get("title"))
                ref_badges = ""
                if refs.get("hrk"):
                    ref_badges += f'<span class="ref-badge" title="Halliday, Resnick & Krane ch. {refs["hrk"]}">HRK {refs["hrk"]}</span>'
                if feynman_url:
                    ref_badges += f'<a href="{feynman_url}" target="_blank" class="ref-badge ref-link" title="Feynman Lectures {refs["feynman"]}">Feynman {refs["feynman"]}</a>'
                elif refs.get("feynman"):
                    ref_badges += f'<span class="ref-badge" title="Feynman Lectures {refs["feynman"]}">Feynman {refs["feynman"]}</span>'
                if refs.get("riley"):
                    ref_badges += f'<span class="ref-badge" title="Riley, Hobson & Bence {refs["riley"]}">Riley {refs["riley"]}</span>'
                if refs.get("sadri"):
                    ref_badges += f'<span class="ref-badge" title="Sadri & Hassani {refs["sadri"]}">Sadri {refs["sadri"]}</span>'
                if refs.get("boas"):
                    ref_badges += f'<span class="ref-badge" title="Boas {refs["boas"]}">Boas {refs["boas"]}</span>'
                if refs.get("other"):
                    ref_badges += f'<span class="ref-badge" title="{refs["other"]}">{refs["other"]}</span>'
                mode_badge = ""
                if refs.get("mode"):
                    mode_colors = {"computational": "#6366f1", "conceptual": "#a855f7", "code": "#06b6d4"}
                    mode_color = mode_colors.get(refs["mode"], "#52525b")
                    mode_badge = f'<span class="mode-badge" style="color:{mode_color};border-color:{mode_color}">{refs["mode"]}</span>'
                chips += f"""
                    <div class="topic-chip {reviewed}" style="border-left-color: {color}">
                        <div class="topic-chip-main">
                            <span class="topic-name">{leaf['code']} {leaf['title']}</span>
                            <span class="topic-meta">{leaf_avg:.0f}%</span>
                        </div>
                        <div class="topic-chip-refs">{ref_badges}{mode_badge}</div>
                    </div>
                """
            return f"""
            <div class="topic-group">
                <div class="topic-group-header">
                    <span class="topic-group-title">{code} {title}</span>
                    <span class="topic-group-avg">{avg:.1f}%</span>
                </div>
                <div class="topics-grid">
                    {chips}
                </div>
            </div>
            """
        else:
            return ""

    tree_html = "".join(render_node(node, 0) for node in tree)

    # Recent attempts
    history_html = ""
    if recent:
        for h in recent:
            pct = (h["marks_awarded"] / h["total_marks"] * 100) if h["total_marks"] else 0
            if pct >= 80:
                result_color = "#22c55e"
                result_bg = "rgba(34, 197, 94, 0.08)"
                border_color = "rgba(34, 197, 94, 0.2)"
                result = "CORRECT"
            elif pct >= 50:
                result_color = "#eab308"
                result_bg = "rgba(234, 179, 8, 0.08)"
                border_color = "rgba(234, 179, 8, 0.2)"
                result = "PARTIAL"
            else:
                result_color = "#ef4444"
                result_bg = "rgba(239, 68, 68, 0.08)"
                border_color = "rgba(239, 68, 68, 0.2)"
                result = "INCORRECT"

            topics = h.get("topics") or "Unknown"
            qnum = h.get("qnum") or "Generated"
            source = h.get("source", "")
            date = h.get("answered_at", "")[:16]
            feedback = (h.get("feedback") or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
            question_text = (h.get("question_text") or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
            user_answer = (h.get("user_answer") or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")

            history_html += f"""
            <details class="history-item" style="border-color: {border_color}; background: {result_bg};">
                <summary class="history-summary">
                    <div class="history-left">
                        <span class="history-result" style="color: {result_color}">{result}</span>
                        <span class="history-score" style="color: {result_color}">{h['marks_awarded']}/{h['total_marks']}</span>
                        <span class="history-topic">{topics}</span>
                    </div>
                    <div class="history-right">
                        <span class="history-paper">{source} {qnum}</span>
                        <span class="history-time">{_format_time(h.get('time_spent_seconds'))}</span>
                        <span class="history-date">{date}</span>
                    </div>
                </summary>
                <div class="history-detail">
                    <div class="history-section">
                        <div class="history-section-label">Question</div>
                        <div class="history-section-content">{question_text}</div>
                    </div>
                    <div class="history-section">
                        <div class="history-section-label">Your Answer</div>
                        <div class="history-section-content">{user_answer}</div>
                    </div>
                    <div class="history-section">
                        <div class="history-section-label">Feedback</div>
                        <div class="history-section-content">{feedback}</div>
                    </div>
                </div>
            </details>
            """
    else:
        history_html = '<p class="empty-state">No attempts yet. Run <code>python -m studybot study &lt;subject&gt;</code> to start.</p>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>UniPhys Dashboard</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <style>
        *, *::before, *::after {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}
        body {{
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif;
            background: #0a0a0a;
            color: #e4e4e7;
            min-height: 100vh;
            line-height: 1.5;
            -webkit-font-smoothing: antialiased;
            -moz-osx-font-smoothing: grayscale;
        }}
        .header {{
            position: sticky;
            top: 0;
            z-index: 50;
            background: rgba(10, 10, 10, 0.8);
            backdrop-filter: blur(12px);
            -webkit-backdrop-filter: blur(12px);
            border-bottom: 1px solid rgba(255, 255, 255, 0.06);
        }}
        .header-inner {{
            max-width: 1100px;
            margin: 0 auto;
            padding: 16px 32px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 12px;
        }}
        .header-left h1 {{
            font-size: 16px;
            font-weight: 600;
            color: #e4e4e7;
            letter-spacing: -0.01em;
        }}
        .header-left p {{
            font-size: 13px;
            color: #52525b;
            font-weight: 400;
            margin-top: 2px;
        }}
        .header-actions {{
            display: flex;
            gap: 8px;
            align-items: center;
        }}
        .subject-select {{
            background: #18181b;
            border: 1px solid rgba(255,255,255,0.06);
            color: #a1a1aa;
            padding: 8px 12px;
            border-radius: 8px;
            font-family: inherit;
            font-size: 13px;
            cursor: pointer;
            outline: none;
        }}
        .subject-select:hover {{
            border-color: rgba(255,255,255,0.1);
        }}
        .container {{
            max-width: 1100px;
            margin: 0 auto;
            padding: 32px 32px 64px;
        }}
        .section-label {{
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            color: #52525b;
            margin-bottom: 12px;
        }}
        .overall-card {{
            padding: 32px;
            margin-bottom: 32px;
        }}
        .overall-top {{
            display: flex;
            align-items: flex-end;
            gap: 12px;
            margin-bottom: 24px;
        }}
        .overall-number {{
            font-size: 56px;
            font-weight: 700;
            letter-spacing: -0.03em;
            line-height: 1;
            color: {overall_color};
        }}
        .overall-suffix {{
            font-size: 24px;
            font-weight: 300;
            color: #52525b;
            margin-bottom: 6px;
        }}
        .overall-sublabel {{
            font-size: 13px;
            color: #52525b;
            font-weight: 400;
            margin-bottom: 20px;
        }}
        .progress-bar-overall {{
            background: #18181b;
            border-radius: 3px;
            height: 4px;
            overflow: hidden;
            margin-bottom: 32px;
        }}
        .progress-bar-overall-fill {{
            height: 100%;
            background: {overall_color};
            border-radius: 3px;
            transition: width 0.6s ease;
        }}
        .stats-grid {{
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 1px;
            background: rgba(255, 255, 255, 0.04);
            border-radius: 12px;
            overflow: hidden;
            border: 1px solid rgba(255, 255, 255, 0.06);
        }}
        .stat-cell {{
            background: #0a0a0a;
            padding: 20px 24px;
        }}
        .stat-value {{
            font-size: 22px;
            font-weight: 600;
            color: #e4e4e7;
            letter-spacing: -0.02em;
        }}
        .stat-label {{
            font-size: 12px;
            color: #52525b;
            font-weight: 400;
            margin-top: 4px;
        }}
        .btn {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 8px 16px;
            border-radius: 8px;
            border: 1px solid rgba(255, 255, 255, 0.06);
            font-family: inherit;
            font-size: 13px;
            font-weight: 500;
            cursor: pointer;
            transition: background 0.2s ease, border-color 0.2s ease;
            background: #18181b;
            color: #a1a1aa;
            text-decoration: none;
        }}
        .btn:hover {{
            background: #27272a;
            border-color: rgba(255, 255, 255, 0.1);
            color: #e4e4e7;
        }}
        .btn-primary {{
            background: #6366f1;
            border-color: #6366f1;
            color: #fff;
        }}
        .btn-primary:hover {{
            background: #5558e6;
            border-color: #5558e6;
            color: #fff;
        }}
        .paper-section {{
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid rgba(255, 255, 255, 0.06);
            border-radius: 12px;
            padding: 24px;
            margin-bottom: 16px;
        }}
        .paper-header {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 12px;
        }}
        .paper-header-left {{
            display: flex;
            align-items: baseline;
            gap: 12px;
        }}
        .paper-title {{
            font-size: 15px;
            font-weight: 600;
            color: #e4e4e7;
        }}
        .paper-avg {{
            font-size: 14px;
            font-weight: 600;
            color: #6366f1;
            font-variant-numeric: tabular-nums;
        }}
        .paper-meta {{
            font-size: 12px;
            color: #3f3f46;
            font-weight: 400;
        }}
        .progress-bar-track {{
            background: #18181b;
            border-radius: 3px;
            height: 4px;
            overflow: hidden;
            margin-bottom: 4px;
        }}
        .progress-bar-track.thin {{
            height: 3px;
        }}
        .progress-bar-fill {{
            height: 100%;
            background: #6366f1;
            border-radius: 3px;
            transition: width 0.5s ease;
        }}
        .module {{
            margin: 20px 0 0 0;
            padding: 16px 0 0 16px;
            border-left: 1px solid rgba(255, 255, 255, 0.06);
        }}
        .module-header {{
            display: flex;
            align-items: baseline;
            justify-content: space-between;
            margin-bottom: 8px;
        }}
        .module-title {{
            font-size: 13px;
            font-weight: 500;
            color: #a1a1aa;
        }}
        .module-avg {{
            font-size: 12px;
            font-weight: 500;
            color: #52525b;
            font-variant-numeric: tabular-nums;
        }}
        .module-children {{
            margin-top: 12px;
        }}
        .topic-group {{
            margin-top: 16px;
            padding: 12px 0 0 12px;
            border-left: 1px solid rgba(255, 255, 255, 0.04);
        }}
        .topic-group-header {{
            display: flex;
            align-items: baseline;
            justify-content: space-between;
            margin-bottom: 8px;
        }}
        .topic-group-title {{
            font-size: 12px;
            font-weight: 500;
            color: #71717a;
        }}
        .topic-group-avg {{
            font-size: 12px;
            font-weight: 500;
            color: #3f3f46;
            font-variant-numeric: tabular-nums;
        }}
        .topics-grid {{
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            margin-top: 8px;
        }}
        .topic-chip {{
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid rgba(255, 255, 255, 0.04);
            border-left: 2px solid #3f3f46;
            padding: 8px 10px 8px 8px;
            border-radius: 6px;
            display: flex;
            flex-direction: column;
            gap: 4px;
            transition: background 0.2s ease;
            cursor: default;
            min-width: 180px;
        }}
        .topic-chip-main {{
            display: flex;
            align-items: baseline;
            justify-content: space-between;
            gap: 8px;
        }}
        .topic-chip-refs {{
            display: flex;
            flex-wrap: wrap;
            gap: 4px;
            align-items: center;
        }}
        .ref-badge {{
            font-size: 9px;
            font-weight: 500;
            color: #71717a;
            background: rgba(255, 255, 255, 0.04);
            padding: 1px 5px;
            border-radius: 3px;
            white-space: nowrap;
        }}
        .ref-link {{
            color: #818cf8;
            text-decoration: none;
            border: 1px solid rgba(129, 140, 248, 0.3);
        }}
        .ref-link:hover {{
            background: rgba(129, 140, 248, 0.1);
            color: #a5b4fc;
        }}
        .mode-badge {{
            font-size: 9px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            padding: 1px 5px;
            border-radius: 3px;
            border: 1px solid;
            background: transparent;
        }}
        .topic-chip:hover {{
            background: rgba(255, 255, 255, 0.04);
        }}
        .topic-chip.reviewed {{
            opacity: 1;
        }}
        .topic-chip.unreviewed {{
            opacity: 0.6;
        }}
        .topic-name {{
            font-size: 12px;
            color: #a1a1aa;
            font-weight: 400;
        }}
        .topic-meta {{
            font-size: 11px;
            color: #3f3f46;
            font-weight: 400;
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }}
        .history-list {{
            margin-bottom: 32px;
        }}
        .history-item {{
            border: 1px solid rgba(255, 255, 255, 0.06);
            border-radius: 10px;
            margin-bottom: 8px;
            overflow: hidden;
            transition: border-color 0.2s ease;
        }}
        .history-item[open] {{
            border-color: rgba(255, 255, 255, 0.12);
        }}
        .history-summary {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 12px 16px;
            cursor: pointer;
            list-style: none;
            user-select: none;
        }}
        .history-summary::-webkit-details-marker {{
            display: none;
        }}
        .history-left {{
            display: flex;
            align-items: center;
            gap: 12px;
            flex-wrap: wrap;
        }}
        .history-result {{
            font-size: 11px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            min-width: 72px;
        }}
        .history-score {{
            font-size: 13px;
            font-weight: 600;
            font-variant-numeric: tabular-nums;
        }}
        .history-topic {{
            font-size: 13px;
            font-weight: 500;
            color: #d4d4d8;
        }}
        .history-right {{
            display: flex;
            align-items: center;
            gap: 12px;
        }}
        .history-paper {{
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #52525b;
            background: rgba(255, 255, 255, 0.04);
            padding: 2px 8px;
            border-radius: 4px;
        }}
        .history-date {{
            font-size: 12px;
            color: #3f3f46;
            font-variant-numeric: tabular-nums;
        }}
        .history-time {{
            font-size: 11px;
            color: #71717a;
            font-variant-numeric: tabular-nums;
            background: rgba(255, 255, 255, 0.03);
            padding: 2px 8px;
            border-radius: 4px;
        }}
        .history-detail {{
            padding: 0 16px 16px;
            border-top: 1px solid rgba(255, 255, 255, 0.04);
        }}
        .history-section {{
            margin-top: 12px;
        }}
        .history-section-label {{
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #52525b;
            margin-bottom: 4px;
        }}
        .history-section-content {{
            font-size: 13px;
            color: #a1a1aa;
            line-height: 1.6;
        }}
        .empty-state {{
            color: #3f3f46;
            font-size: 13px;
            font-weight: 400;
            padding: 8px 0;
        }}
        code {{
            font-family: 'SF Mono', 'Fira Code', monospace;
            font-size: 12px;
            background: rgba(255,255,255,0.04);
            padding: 2px 6px;
            border-radius: 4px;
            color: #a1a1aa;
        }}
        .roadmap-card {{
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid rgba(255, 255, 255, 0.06);
            border-radius: 12px;
            padding: 24px;
            margin-bottom: 32px;
        }}
        .roadmap-header {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 16px;
            flex-wrap: wrap;
            gap: 12px;
        }}
        .roadmap-title {{
            font-size: 15px;
            font-weight: 600;
            color: #e4e4e7;
        }}
        .roadmap-controls {{
            display: flex;
            gap: 8px;
            align-items: center;
            flex-wrap: wrap;
        }}
        .roadmap-input {{
            background: #18181b;
            border: 1px solid rgba(255,255,255,0.06);
            color: #a1a1aa;
            padding: 6px 10px;
            border-radius: 6px;
            font-family: inherit;
            font-size: 12px;
            width: 120px;
        }}
        .roadmap-input:focus {{
            border-color: rgba(99, 102, 241, 0.5);
            outline: none;
        }}
        .roadmap-label {{
            font-size: 11px;
            color: #52525b;
            font-weight: 500;
        }}
        .roadmap-stats {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
            gap: 1px;
            background: rgba(255, 255, 255, 0.04);
            border-radius: 8px;
            overflow: hidden;
            margin-bottom: 20px;
        }}
        .roadmap-stat {{
            background: #0a0a0a;
            padding: 12px 16px;
        }}
        .roadmap-stat-value {{
            font-size: 18px;
            font-weight: 600;
            color: #e4e4e7;
        }}
        .roadmap-stat-label {{
            font-size: 11px;
            color: #52525b;
            margin-top: 2px;
        }}
        .roadmap-modules {{
            display: flex;
            flex-direction: column;
            gap: 8px;
        }}
        .roadmap-module {{
            display: flex;
            align-items: center;
            gap: 12px;
            padding: 10px 14px;
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid rgba(255, 255, 255, 0.04);
            border-radius: 8px;
            transition: background 0.2s;
        }}
        .roadmap-module:hover {{
            background: rgba(255, 255, 255, 0.04);
        }}
        .roadmap-module-rank {{
            font-size: 11px;
            font-weight: 700;
            color: #52525b;
            min-width: 20px;
        }}
        .roadmap-module-info {{
            flex: 1;
            min-width: 0;
        }}
        .roadmap-module-title {{
            font-size: 13px;
            font-weight: 500;
            color: #d4d4d8;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}
        .roadmap-module-meta {{
            font-size: 11px;
            color: #52525b;
            margin-top: 2px;
        }}
        .roadmap-module-progress {{
            width: 80px;
            text-align: right;
        }}
        .roadmap-module-pct {{
            font-size: 12px;
            font-weight: 600;
            color: #6366f1;
        }}
        .roadmap-module-bar {{
            height: 3px;
            background: #18181b;
            border-radius: 2px;
            margin-top: 4px;
            overflow: hidden;
        }}
        .roadmap-module-bar-fill {{
            height: 100%;
            background: #6366f1;
            border-radius: 2px;
        }}
        .roadmap-priority {{
            font-size: 9px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            padding: 2px 6px;
            border-radius: 3px;
        }}
        .priority-high {{
            color: #22c55e;
            background: rgba(34, 197, 94, 0.1);
        }}
        .priority-medium {{
            color: #eab308;
            background: rgba(234, 179, 8, 0.1);
        }}
        .priority-low {{
            color: #52525b;
            background: rgba(255, 255, 255, 0.04);
        }}
        .roadmap-status {{
            font-size: 12px;
            padding: 8px 12px;
            border-radius: 6px;
            margin-top: 12px;
        }}
        .status-on-track {{
            background: rgba(34, 197, 94, 0.1);
            color: #22c55e;
            border: 1px solid rgba(34, 197, 94, 0.2);
        }}
        .status-behind {{
            background: rgba(234, 179, 8, 0.1);
            color: #eab308;
            border: 1px solid rgba(234, 179, 8, 0.2);
        }}
        .status-critical {{
            background: rgba(239, 68, 68, 0.1);
            color: #ef4444;
            border: 1px solid rgba(239, 68, 68, 0.2);
        }}
        @media (max-width: 720px) {{
            .container {{ padding: 20px 16px 48px; }}
            .header-inner {{ padding: 12px 16px; }}
            .stats-grid {{ grid-template-columns: repeat(2, 1fr); }}
            .overall-number {{ font-size: 40px; }}
            .paper-section {{ padding: 16px; }}
        }}
    </style>
</head>
<body>
    <div class="header">
        <div class="header-inner">
            <div class="header-left">
                <h1>UniPhys</h1>
                <p>{subject['name']}</p>
            </div>
            <div class="header-actions">
                <select class="subject-select" onchange="location.href='/?subject='+this.value">
                    {subject_options}
                </select>
                {f'''<a href="/study?subject={subject_id}" class="btn" style="text-decoration:none; background:#eab308; border-color:#eab308; color:#0a0a0a;">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polygon points="5 3 19 12 5 21 5 3"/></svg>
                    Resume ({unfinished["done"]}/{unfinished["total"]})
                </a>''' if unfinished else ''}
                <a href="/study?subject={subject_id}" class="btn" style="text-decoration:none;">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/></svg>
                    Study
                </a>
                <a href="/learn?subject={subject_id}" class="btn" style="text-decoration:none;">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/><path d="M12 8v8"/><path d="M8 12h8"/></svg>
                    Learn
                </a>
                <a href="/notebook?subject={subject_id}" class="btn" style="text-decoration:none;">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
                    Notebook
                </a>
                <button class="btn" onclick="location.reload()">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
                    Refresh
                </button>
            </div>
        </div>
    </div>

    <div class="container">
        <div class="overall-card">
            <div class="overall-top">
                <span class="overall-number">{overall:.1f}</span>
                <span class="overall-suffix">%</span>
            </div>
            <div class="overall-sublabel">{stats['leaf_total']} spec points tracked</div>
            <div class="progress-bar-overall">
                <div class="progress-bar-overall-fill" style="width: {overall:.1f}%"></div>
            </div>
        </div>

        <div class="stats-grid">
            <div class="stat-cell">
                <div class="stat-value">{stats['leaf_total']}</div>
                <div class="stat-label">Spec points</div>
            </div>
            <div class="stat-cell">
                <div class="stat-value">{stats['attempt_count']}</div>
                <div class="stat-label">Questions answered</div>
            </div>
            <div class="stat-cell">
                <div class="stat-value">{stats['accuracy']:.0f}%</div>
                <div class="stat-label">Accuracy</div>
            </div>
            <div class="stat-cell">
                <div class="stat-value">{stats['total_questions']}</div>
                <div class="stat-label">Question bank</div>
            </div>
        </div>

        <div style="height: 32px"></div>

        <p class="section-label">Recent Attempts</p>
        <div class="history-list">
            {history_html}
        </div>

        <p class="section-label">Study Roadmap</p>
        <div class="roadmap-card" id="roadmap-card">
            <div class="roadmap-header">
                <span class="roadmap-title">Recommended Study Order</span>
                <div class="roadmap-controls">
                    <span class="roadmap-label">Target date:</span>
                    <input type="date" class="roadmap-input" id="roadmap-target" value="">
                    <span class="roadmap-label">Hours/week:</span>
                    <input type="number" class="roadmap-input" id="roadmap-hours" value="20" min="1" max="80" style="width:60px">
                    <button class="btn" onclick="updateRoadmap()" style="padding:6px 12px;font-size:12px;">Update</button>
                </div>
            </div>
            <div class="roadmap-stats" id="roadmap-stats">
                <div class="roadmap-stat">
                    <div class="roadmap-stat-value" id="roadmap-total">—</div>
                    <div class="roadmap-stat-label">Total topics</div>
                </div>
                <div class="roadmap-stat">
                    <div class="roadmap-stat-value" id="roadmap-mastered">—</div>
                    <div class="roadmap-stat-label">Mastered (≥70%)</div>
                </div>
                <div class="roadmap-stat">
                    <div class="roadmap-stat-value" id="roadmap-progress">—</div>
                    <div class="roadmap-stat-label">In progress</div>
                </div>
                <div class="roadmap-stat">
                    <div class="roadmap-stat-value" id="roadmap-remaining">—</div>
                    <div class="roadmap-stat-label">Not started</div>
                </div>
            </div>
            <div class="roadmap-modules" id="roadmap-modules">
                <div style="color:#52525b;font-size:13px;padding:12px;">Loading roadmap...</div>
            </div>
            <div id="roadmap-status"></div>
        </div>

        <p class="section-label">Spec Coverage</p>
        {tree_html}
    </div>

    <script>
    const SUBJECT_ID = {subject_id};
    const MODULE_PRIORITY = ['PHYS107','PHYS108','PHYS101','PHYS103','PHYS102','PHYS104','PHYS105','PHYS106','PHYS155'];

    async function loadRoadmap() {{
        try {{
            const url = '/api/study-plan' + (SUBJECT_ID ? `?subject_id=${{SUBJECT_ID}}` : '');
            const res = await fetch(url);
            const data = await res.json();
            if (!data.ok) throw new Error(data.error);

            document.getElementById('roadmap-total').textContent = data.total_leaves;
            document.getElementById('roadmap-mastered').textContent = data.mastered;
            document.getElementById('roadmap-progress').textContent = data.in_progress;
            document.getElementById('roadmap-remaining').textContent = data.not_started;

            const modules = data.modules || [];
            const sorted = MODULE_PRIORITY
                .map(code => modules.find(m => m.code === code))
                .filter(Boolean);
            const remaining = modules.filter(m => !MODULE_PRIORITY.includes(m.code));
            const allModules = [...sorted, ...remaining];

            let html = '';
            allModules.forEach((m, i) => {{
                const pct = Math.round((m.score || 0) * 100);
                const priority = i < 2 ? 'high' : i < 5 ? 'medium' : 'low';
                const priorityLabel = priority === 'high' ? 'Priority' : priority === 'medium' ? 'Core' : 'Later';
                html += `
                    <div class="roadmap-module">
                        <span class="roadmap-module-rank">${{i + 1}}</span>
                        <div class="roadmap-module-info">
                            <div class="roadmap-module-title">${{m.code}} — ${{m.title}}</div>
                            <div class="roadmap-module-meta">
                                <span class="roadmap-priority priority-${{priority}}">${{priorityLabel}}</span>
                            </div>
                        </div>
                        <div class="roadmap-module-progress">
                            <div class="roadmap-module-pct">${{pct}}%</div>
                            <div class="roadmap-module-bar">
                                <div class="roadmap-module-bar-fill" style="width:${{pct}}%"></div>
                            </div>
                        </div>
                    </div>
                `;
            }});
            document.getElementById('roadmap-modules').innerHTML = html || '<div style="color:#52525b;font-size:13px;padding:12px;">No modules found.</div>';
            updateRoadmapStatus(data);
        }} catch (e) {{
            document.getElementById('roadmap-modules').innerHTML = `<div style="color:#52525b;font-size:13px;padding:12px;">Failed to load: ${{e.message}}</div>`;
        }}
    }}

    function updateRoadmapStatus(data) {{
        const targetInput = document.getElementById('roadmap-target');
        const hoursInput = document.getElementById('roadmap-hours');
        const statusEl = document.getElementById('roadmap-status');

        if (!targetInput.value) {{
            const saved = localStorage.getItem('roadmap-target');
            if (saved) targetInput.value = saved;
            else {{
                const d = new Date();
                d.setMonth(d.getMonth() + 4);
                targetInput.value = d.toISOString().split('T')[0];
            }}
        }}
        const savedHours = localStorage.getItem('roadmap-hours');
        if (savedHours) hoursInput.value = savedHours;

        const target = new Date(targetInput.value);
        const now = new Date();
        const daysLeft = Math.max(0, Math.ceil((target - now) / (1000 * 60 * 60 * 24)));
        const weeksLeft = Math.ceil(daysLeft / 7);
        const hoursPerWeek = parseInt(hoursInput.value) || 20;
        const totalHoursLeft = weeksLeft * hoursPerWeek;

        const remaining = data.not_started + data.in_progress;
        const hoursPerTopic = 3;
        const hoursNeeded = remaining * hoursPerTopic;

        let statusClass, statusText;
        if (remaining === 0) {{
            statusClass = 'status-on-track';
            statusText = 'All topics covered! Keep reviewing to maintain mastery.';
        }} else if (totalHoursLeft >= hoursNeeded) {{
            statusClass = 'status-on-track';
            statusText = `On track: ${{weeksLeft}} weeks left, ~${{totalHoursLeft}}h available for ${{remaining}} topics (${{hoursNeeded}}h needed at ~${{hoursPerTopic}}h/topic).`;
        }} else if (totalHoursLeft >= hoursNeeded * 0.6) {{
            statusClass = 'status-behind';
            statusText = `Tight schedule: ${{weeksLeft}} weeks left, ~${{totalHoursLeft}}h available but ${{hoursNeeded}}h needed. Consider increasing hours or extending deadline.`;
        }} else {{
            statusClass = 'status-critical';
            statusText = `Behind: Only ~${{totalHoursLeft}}h available for ${{remaining}} topics (${{hoursNeeded}}h needed). Increase hours/week or extend deadline.`;
        }}
        statusEl.innerHTML = `<div class="roadmap-status ${{statusClass}}">${{statusText}}</div>`;
    }}

    function updateRoadmap() {{
        const target = document.getElementById('roadmap-target').value;
        const hours = document.getElementById('roadmap-hours').value;
        localStorage.setItem('roadmap-target', target);
        localStorage.setItem('roadmap-hours', hours);
        loadRoadmap();
    }}

    loadRoadmap();
    </script>
</body>
</html>"""


def _error_html(msg: str) -> str:
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Error</title>
    <style>body{{background:#0a0a0a;color:#e4e4e7;font-family:Inter,sans-serif;padding:40px;}}</style>
    </head><body><h2>UniPhys Dashboard</h2><p>{msg}</p></body></html>"""


class DashboardHandler(SimpleHTTPRequestHandler):
    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8")
        return json.loads(body) if body else {}

    def _send_json(self, data: dict, status: int = 200):
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            # API responses must never be cached — a stale grounding/lesson response
            # otherwise sticks in the browser across refreshes.
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())
        except (BrokenPipeError, ConnectionResetError):
            # Client closed the connection before we replied — common when a slow
            # LLM call (lesson/derivation/drill generation) outlasts the browser's
            # patience or the user navigates away. The work is done/cached; just
            # don't crash the handler thread trying to write to a dead socket.
            return

    def _serve_spa(self):
        """Serve the single-page-app shell (static/index.html) for any
        front-end route, so client-side routing and deep-link refresh work."""
        index = config.ROOT / "static" / "index.html"
        if not index.exists():
            self.send_error(503, "SPA bundle missing. Run: npm install && npm run build")
            return
        try:
            content = index.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/dashboard":
            self._handle_dashboard_api(qs)
        elif path == "/api/notebook":
            self._handle_notebook_api(qs)
        elif path == "/api/roadmap":
            self._handle_roadmap_api(qs)
        elif path == "/api/review":
            self._handle_review_api(qs)
        elif path == "/api/formulas":
            self._handle_formulas_api(qs)
        elif path == "/api/derive/start":
            self._handle_derive_start(qs)
        elif path == "/api/drill/start":
            self._handle_drill_start(qs)
        elif path == "/api/search":
            self._handle_search(qs)
        elif path == "/api/settings":
            self._handle_settings_get()
        elif path == "/api/worklog":
            self._handle_worklog_get()
        elif path == "/export/db":
            self._handle_export_db()
        elif path == "/export/notes":
            self._handle_export_notes(qs)
        elif path == "/export/progress":
            self._handle_export_progress(qs)
        elif path.startswith("/static/"):
            self._handle_static(path)
        elif path == "/api/study/complete":
            self._handle_study_complete(qs)
        elif path == "/api/study/build-status":
            self._handle_build_status(qs)
        elif path == "/api/study/resume":
            self._handle_study_resume(qs)
        elif path == "/api/study/topics":
            self._handle_study_topics(qs)
        elif path == "/api/papers":
            self._handle_papers(qs)
        elif path == "/api/model-options":
            self._handle_model_options()
        elif path == "/api/study-plan":
            self._handle_study_plan(qs)
        elif path == "/api/subjects":
            self._handle_subjects_api()
        elif path == "/api/learn/topics":
            self._handle_learn_topics(qs)
        elif path == "/api/learn/pdfs":
            self._handle_learn_pdfs(qs)
        elif path.startswith("/api/learn/pdf/"):
            tail = path[len("/api/learn/pdf/"):]
            parts = tail.split("/", 1)
            pdf_id = parts[0]
            sub = parts[1] if len(parts) > 1 else ""
            if sub == "meta":
                self._handle_learn_pdf_meta(pdf_id)
            elif sub == "":
                self._handle_learn_pdf_serve(pdf_id)
            else:
                self.send_error(404)
        elif path.startswith("/api/learn/lesson/"):
            tail = path[len("/api/learn/lesson/"):]
            parts = tail.split("/", 1)
            topic_id = parts[0]
            sub = parts[1] if len(parts) > 1 else ""
            if sub == "":
                self._handle_lesson_get(topic_id)
            else:
                self.send_error(404)
        elif path.startswith("/api/learn/grounding/"):
            topic_id = path[len("/api/learn/grounding/"):]
            self._handle_grounding_status(topic_id)
        elif path.startswith("/api/learn/topic-detail/"):
            topic_id = path[len("/api/learn/topic-detail/"):]
            self._handle_topic_detail(topic_id)
        elif path == "/paper-pdf":
            self._handle_paper_pdf(qs)
        elif path == "/api/questions/imported":
            self._handle_imported_questions(qs)
        elif path.startswith("/api/questions/image/"):
            self._handle_question_image_serve(path[len("/api/questions/image/"):])
        elif path.startswith("/api/"):
            self.send_error(404)
        else:
            self._serve_spa()

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/study/start":
            self._handle_study_start()
        elif path == "/api/study/submit":
            self._handle_study_submit()
        elif path == "/api/study/submit-stream":
            self._handle_study_submit_stream()
        elif path == "/api/study/skip":
            self._handle_study_skip()
        elif path == "/api/study/consolidate":
            self._handle_study_consolidate()
        elif path == "/api/study/flag":
            self._handle_study_flag()
        elif path == "/api/study/discard":
            self._handle_study_discard()
        elif path == "/api/study/mock-start":
            self._handle_mock_start()
        elif path == "/api/study/mock-submit":
            self._handle_mock_submit()
        elif path == "/api/study/mark-learned":
            self._handle_mark_learned()
        elif path == "/api/derive/grade-step":
            self._handle_derive_grade_step()
        elif path == "/api/derive/hint":
            self._handle_derive_hint()
        elif path == "/api/derive/finish":
            self._handle_derive_finish()
        elif path == "/api/drill/grade":
            self._handle_drill_grade()
        elif path == "/api/drill/finish":
            self._handle_drill_finish()
        elif path == "/api/drill/harvest":
            self._handle_drill_harvest()
        elif path == "/api/learn/toggle":
            self._handle_learn_toggle()
        elif path == "/api/learn/upload-pdf":
            self._handle_learn_upload_pdf()
        elif path == "/api/settings":
            self._handle_settings_save()
        elif path == "/api/worklog":
            self._handle_worklog_log()
        elif path == "/api/review/mark":
            self._handle_review_mark()
        elif path.startswith("/api/learn/pdf/") and path.endswith("/page"):
            pdf_id = path[len("/api/learn/pdf/"):-len("/page")]
            self._handle_learn_pdf_page(pdf_id)
        elif path.startswith("/api/learn/lesson/") and (path.endswith("/generate") or path.endswith("/regenerate")):
            force = path.endswith("/regenerate")
            suffix = "/regenerate" if force else "/generate"
            topic_id = path[len("/api/learn/lesson/"):-len(suffix)]
            self._handle_lesson_generate(topic_id, force=force)
        elif path.startswith("/api/learn/grounding/") and path.endswith("/index"):
            topic_id = path[len("/api/learn/grounding/"):-len("/index")]
            self._handle_grounding_index(topic_id)
        elif path.startswith("/api/learn/grounding/") and path.endswith("/parse"):
            topic_id = path[len("/api/learn/grounding/"):-len("/parse")]
            self._handle_grounding_parse(topic_id)
        elif path == "/api/questions/import":
            self._handle_questions_import()
        elif path == "/api/questions/check":
            self._handle_question_check()
        elif path.startswith("/api/questions/") and path.endswith("/image"):
            qid = path[len("/api/questions/"):-len("/image")]
            self._handle_question_image_upload(qid)
        else:
            self.send_error(404)

    def do_DELETE(self):
        path = urlparse(self.path).path
        if path.startswith("/api/questions/"):
            self._handle_delete_question(path[len("/api/questions/"):].strip("/"))
        elif path.startswith("/api/learn/pdf/"):
            pdf_id = path.split("/")[-1]
            self._handle_learn_delete_pdf(pdf_id)
        else:
            self.send_error(404)

    def _resolve_subject_id(self, requested) -> int | None:
        """Use the requested subject if it exists; otherwise the first subject."""
        with connect() as conn:
            if requested is not None:
                row = conn.execute(
                    "SELECT id FROM subjects WHERE id = ?", (requested,)
                ).fetchone()
                if row:
                    return row["id"]
            row = conn.execute("SELECT id FROM subjects ORDER BY id LIMIT 1").fetchone()
            return row["id"] if row else None

    def _handle_study_start(self):
        """Kick off session generation in a background thread, return a build_id.
        Client polls /api/study/build-status?build_id=… for progress + final session_id."""
        try:
            data = self._read_json()
            requested = data.get("subject_id")
            if requested is not None:
                try:
                    requested = int(requested)
                except (TypeError, ValueError):
                    requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject found. Run extract-spec first."})
                return

            raw_topics = data.get("topic_ids") or []
            topic_ids: list[int] = []
            for t in raw_topics:
                try:
                    topic_ids.append(int(t))
                except (TypeError, ValueError):
                    pass
            topic_ids = topic_ids or None
            topic_mode = data.get("topic_mode", "weakest")
            if topic_mode not in ("weakest", "random"):
                topic_mode = "weakest"

            try:
                n_new = int(data.get("n_new")) if data.get("n_new") is not None else None
            except (TypeError, ValueError):
                n_new = None
            try:
                difficulty = int(data.get("difficulty", 3))
            except (TypeError, ValueError):
                difficulty = 3
            with connect() as _conn:
                _subj_row = _conn.execute(
                    "SELECT name FROM subjects WHERE id = ?", (subject_id,)
                ).fetchone()
            _is_uniphys = _subj_row and ("university" in _subj_row["name"].lower() or "liverpool" in _subj_row["name"].lower())
            if _is_uniphys:
                if difficulty not in (1, 2, 3, 4, 5):
                    difficulty = 3
            else:
                if difficulty not in (3, 4, 5, 6):
                    difficulty = 3
            mode = data.get("mode", "computational")
            if mode not in ("computational", "conceptual", "code", "mixed"):
                mode = "computational"
            use_past_paper_style = bool(data.get("use_past_paper_style", True))

            provider = data.get("provider", "")
            gen_model = data.get("model", "") or None

            # Override env vars so build_session picks them up via config
            if provider:
                os.environ["GEN_PROVIDER"] = provider
            if gen_model:
                os.environ["GEN_MODEL"] = gen_model

            build_id = f"b{int(datetime.now().timestamp() * 1000)}"
            with _BUILDS_LOCK:
                _BUILDS[build_id] = {"events": [], "done": False, "session_id": None, "error": None}

            def progress_cb(done, total, label):
                with _BUILDS_LOCK:
                    _BUILDS[build_id]["events"].append({"done": done, "total": total, "label": label})

            def worker():
                try:
                    effective_mode = mode
                    if mode == "mixed":
                        import random as _rnd
                        effective_mode = _rnd.choice(["computational", "conceptual"])
                    sid = build_session(
                        subject_id,
                        topic_ids=topic_ids,
                        topic_mode=topic_mode,
                        n_new=n_new,
                        difficulty=difficulty,
                        use_past_paper_style=use_past_paper_style,
                        progress_cb=progress_cb,
                        gen_model=gen_model,
                        mode=effective_mode,
                    )
                    with _BUILDS_LOCK:
                        _BUILDS[build_id]["session_id"] = sid
                        _BUILDS[build_id]["done"] = True
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    with _BUILDS_LOCK:
                        _BUILDS[build_id]["error"] = str(e)
                        _BUILDS[build_id]["done"] = True

            threading.Thread(target=worker, daemon=True).start()
            self._send_json({"ok": True, "build_id": build_id})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_build_status(self, qs: dict):
        build_id = qs.get("build_id", [None])[0]
        with _BUILDS_LOCK:
            state = _BUILDS.get(build_id)
            if not state:
                self._send_json({"ok": False, "error": "Unknown build_id"})
                return
            payload = {
                "ok": True,
                "events": list(state["events"]),
                "done": state["done"],
                "error": state["error"],
                "session_id": state["session_id"],
            }
        if state["done"] and state["session_id"]:
            payload["questions"] = self._fetch_session_questions(state["session_id"])
            with _BUILDS_LOCK:
                _BUILDS.pop(build_id, None)
        self._send_json(payload)

    def _fetch_session_questions(self, session_id: int) -> list[dict]:
        with connect() as conn:
            rows = conn.execute(
                """
                SELECT sq.position, sq.kind, q.id AS question_id, q.text, q.marks,
                       q.qnum, q.markscheme, q.figure,
                       p.id AS paper_id, p.label AS paper_label
                FROM session_questions sq
                JOIN questions q ON q.id = sq.question_id
                LEFT JOIN papers p ON p.id = q.paper_id
                WHERE sq.session_id = ?
                ORDER BY sq.position
                """,
                (session_id,),
            ).fetchall()
        return [
            {
                "position": r["position"],
                "question_id": r["question_id"],
                "text": r["text"],
                "marks": r["marks"],
                "qnum": r["qnum"] or "",
                "kind": r["kind"],
                "markscheme": r["markscheme"] or "",
                "figure": json.loads(r["figure"]) if r["figure"] else None,
                "paper_id": r["paper_id"],
                "paper_label": r["paper_label"] or "",
            }
            for r in rows
        ]

    def _get_session_resume_data(self, session_id: int) -> dict:
        """Fetch full resume data for a single session."""
        questions = self._fetch_session_questions(session_id)
        with connect() as conn:
            attempted = conn.execute(
                """
                SELECT sq.position, a.marks_awarded, a.total_marks, a.sm2_grade,
                       a.feedback, a.user_answer, sq.consolidation
                FROM session_questions sq
                LEFT JOIN attempts a ON a.id = sq.attempt_id
                WHERE sq.session_id = ?
                ORDER BY sq.position
                """,
                (session_id,),
            ).fetchall()
        attempts = []
        for r in attempted:
            if r["marks_awarded"] is not None:
                attempts.append({
                    "position": r["position"],
                    "marks_awarded": r["marks_awarded"],
                    "total_marks": r["total_marks"],
                    "sm2_grade": r["sm2_grade"],
                    "feedback": r["feedback"] or "",
                    "user_answer": r["user_answer"] or "",
                    "consolidation": r["consolidation"] or "",
                })
        return {
            "session_id": session_id,
            "questions": questions,
            "attempts": attempts,
        }

    def _handle_study_resume(self, qs: dict):
        """Return all unfinished sessions for a subject, or resume a specific one."""
        try:
            requested = qs.get("subject_id", [None])[0]
            if requested is not None:
                try:
                    requested = int(requested)
                except ValueError:
                    requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": True, "sessions": []})
                return
            
            # Check if a specific session_id was requested
            specific_session = qs.get("session_id", [None])[0]
            if specific_session is not None:
                try:
                    specific_session = int(specific_session)
                    data = self._get_session_resume_data(specific_session)
                    self._send_json({"ok": True, **data})
                    return
                except ValueError:
                    pass
            
            with connect() as conn:
                rows = conn.execute(
                    """
                    SELECT s.id, s.started_at, s.mode,
                           (SELECT COUNT(*) FROM session_questions WHERE session_id = s.id) AS total,
                           (SELECT COUNT(*) FROM session_questions 
                            WHERE session_id = s.id AND attempt_id IS NOT NULL) AS done
                    FROM sessions s
                    WHERE s.subject_id = ? AND s.completed_at IS NULL
                    ORDER BY s.started_at DESC
                    """,
                    (subject_id,),
                ).fetchall()
            
            sessions = []
            for r in rows:
                if r["total"] == 0:
                    continue
                sessions.append({
                    "session_id": r["id"],
                    "started_at": r["started_at"],
                    "mode": r["mode"],
                    "total": r["total"],
                    "done": r["done"],
                })
            
            self._send_json({"ok": True, "sessions": sessions})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_study_submit(self):
        try:
            data = self._read_json()
            session_id = data.get("session_id")
            position = data.get("position")
            answer = data.get("answer", "").strip()
            final_answer = (data.get("final_answer") or "").strip() or None
            time_spent = _parse_time_spent(data.get("time_spent_seconds"))
            if session_id is None or position is None:
                self._send_json({"ok": False, "error": "Missing session_id or position"})
                return
            # Get question_id from session
            with connect() as conn:
                row = conn.execute(
                    "SELECT question_id FROM session_questions WHERE session_id = ? AND position = ?",
                    (session_id, position),
                ).fetchone()
            if not row:
                self._send_json({"ok": False, "error": "Question not found in session"})
                return
            question_id = row["question_id"]
            result = grade_answer(question_id, answer, final_answer)
            record_attempt(
                question_id=question_id,
                session_id=session_id,
                position=position,
                user_answer=answer,
                grade_result=result,
                time_spent_seconds=time_spent,
            )
            self._send_json({
                "ok": True,
                "marks_awarded": result["marks_awarded"],
                "total_marks": result["total_marks"],
                "sm2_grade": result["sm2_grade"],
                "feedback": result["feedback"],
                "error_tags": result.get("error_tags", []),
            })
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_study_skip(self):
        """Skip a question without grading — no API call, just record a minimal attempt."""
        try:
            data = self._read_json()
            session_id = data.get("session_id")
            position = data.get("position")
            time_spent = _parse_time_spent(data.get("time_spent_seconds"))
            if session_id is None or position is None:
                self._send_json({"ok": False, "error": "Missing session_id or position"})
                return
            with connect() as conn:
                row = conn.execute(
                    "SELECT question_id FROM session_questions WHERE session_id = ? AND position = ?",
                    (session_id, position),
                ).fetchone()
                if not row:
                    self._send_json({"ok": False, "error": "Question not found in session"})
                    return
                question_id = row["question_id"]
                q = conn.execute(
                    "SELECT marks FROM questions WHERE id = ?", (question_id,)
                ).fetchone()
                total_marks = q["marks"] if q else 0
                cur = conn.execute(
                    "INSERT INTO attempts(question_id, user_answer, marks_awarded, total_marks, sm2_grade, feedback, time_spent_seconds, error_tags) "
                    "VALUES(?,'[skipped]',0,?,0,'Skipped without answering.',?,'') "
                    "RETURNING id",
                    (question_id, total_marks, time_spent),
                )
                attempt_id = cur.fetchone()["id"]
                conn.execute(
                    "UPDATE session_questions SET attempt_id = ? "
                    "WHERE session_id = ? AND position = ?",
                    (attempt_id, session_id, position),
                )
                conn.commit()
            self._send_json({"ok": True, "skipped": True, "marks_awarded": 0, "total_marks": total_marks})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_study_topics(self, qs: dict):
        """Return all leaf topics (with content) for a subject for the picker UI."""
        try:
            requested = qs.get("subject_id", [None])[0]
            if requested is not None:
                try:
                    requested = int(requested)
                except ValueError:
                    requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return
            with connect() as conn:
                rows = conn.execute(
                    """
                    SELECT t.id, t.code, t.title, t.learned,
                           COALESCE(m.score, 0.0) AS score,
                           m.last_reviewed
                    FROM topics t
                    LEFT JOIN mastery m ON m.topic_id = t.id
                    WHERE t.subject_id = ? AND COALESCE(t.content, '') != ''
                    ORDER BY t.code
                    """,
                    (subject_id,),
                ).fetchall()
            topics = [
                {
                    "id": r["id"],
                    "code": r["code"],
                    "title": r["title"],
                    "score": float(r["score"] or 0.0),
                    "reviewed": r["last_reviewed"] is not None,
                    "learned": bool(r["learned"]),
                }
                for r in rows
            ]
            self._send_json({"ok": True, "topics": topics})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_papers(self, qs: dict):
        try:
            requested = qs.get("subject_id", [None])[0]
            if requested is not None:
                try:
                    requested = int(requested)
                except ValueError:
                    requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return
            with connect() as conn:
                rows = conn.execute(
                    """
                    SELECT p.id, p.label,
                           (SELECT COUNT(*) FROM questions q WHERE q.paper_id = p.id) AS n_questions,
                           (SELECT COALESCE(SUM(q.marks), 0) FROM questions q WHERE q.paper_id = p.id) AS total_marks
                    FROM papers p
                    WHERE p.subject_id = ?
                    ORDER BY p.label
                    """,
                    (subject_id,),
                ).fetchall()
            papers = [
                {
                    "id": r["id"],
                    "label": r["label"],
                    "n_questions": r["n_questions"],
                    "total_marks": r["total_marks"],
                }
                for r in rows
                if r["n_questions"] > 0
            ]
            self._send_json({"ok": True, "papers": papers})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_model_options(self):
        try:
            self._send_json({
                "ok": True,
                "current_provider": config.GEN_PROVIDER,
                "current_model": config.GEN_MODEL,
                "providers": [
                    {"id": "anthropic", "label": "Claude Sonnet 4.6", "model": "claude-sonnet-4-6"},
                    {"id": "anthropic", "label": "Claude Haiku 4.5", "model": "claude-haiku-4-5"},
                    {"id": "claude-cli", "label": "Claude CLI — Sonnet 4.6", "model": "claude-sonnet-4-6"},
                    {"id": "claude-cli", "label": "Claude CLI — Opus 4.7", "model": "claude-opus-4-7"},
                ],
            })
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_subjects_api(self):
        try:
            subjects = _get_subjects()
            self._send_json({"ok": True, "subjects": subjects})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_study_plan(self, qs: dict):
        try:
            requested = qs.get("subject_id", [None])[0]
            if requested is not None:
                try:
                    requested = int(requested)
                except ValueError:
                    requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return
            with connect() as conn:
                modules = conn.execute(
                    """
                    SELECT t.code, t.title,
                           COALESCE(m.score, 0.0) AS score,
                           m.last_reviewed
                    FROM topics t
                    LEFT JOIN mastery m ON m.topic_id = t.id
                    WHERE t.subject_id = ? AND t.depth = 0
                    ORDER BY t.code
                    """,
                    (subject_id,),
                ).fetchall()
                leaves = conn.execute(
                    """
                    SELECT t.code, t.title,
                           COALESCE(m.score, 0.0) AS score,
                           m.last_reviewed
                    FROM topics t
                    LEFT JOIN mastery m ON m.topic_id = t.id
                    WHERE t.subject_id = ? AND t.depth = 2
                      AND COALESCE(t.content, '') != ''
                    ORDER BY t.code
                    """,
                    (subject_id,),
                ).fetchall()
            total_leaves = len(leaves)
            mastered = sum(1 for l in leaves if l["score"] >= 0.7)
            in_progress = sum(1 for l in leaves if 0 < l["score"] < 0.7)
            not_started = total_leaves - mastered - in_progress
            self._send_json({
                "ok": True,
                "modules": [dict(m) for m in modules],
                "total_leaves": total_leaves,
                "mastered": mastered,
                "in_progress": in_progress,
                "not_started": not_started,
            })
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_paper_pdf(self, qs: dict):
        """Serve the original question-paper PDF for a given question."""
        try:
            qid = qs.get("question_id", [None])[0]
            if qid is None:
                self.send_error(400, "Missing question_id")
                return
            try:
                qid = int(qid)
            except (TypeError, ValueError):
                self.send_error(400, "Invalid question_id")
                return
            with connect() as conn:
                row = conn.execute(
                    "SELECT p.qp_path FROM questions q JOIN papers p ON p.id = q.paper_id WHERE q.id = ?",
                    (qid,),
                ).fetchone()
            if not row or not row["qp_path"]:
                self.send_error(404, "PDF not found")
                return
            path = Path(row["qp_path"])
            if not path.exists():
                self.send_error(404, "PDF file missing")
                return
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'inline; filename="{path.name}"')
            self.end_headers()
            self.wfile.write(data)
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_mock_start(self):
        try:
            data = self._read_json()
            requested = data.get("subject_id")
            if requested is not None:
                try:
                    requested = int(requested)
                except (TypeError, ValueError):
                    requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return
            try:
                paper_id = int(data.get("paper_id"))
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "Missing or invalid paper_id"})
                return
            session_id = build_mock_session(subject_id, paper_id)
            questions = self._fetch_session_questions(session_id)
            with connect() as conn:
                paper = conn.execute(
                    "SELECT label FROM papers WHERE id = ?", (paper_id,)
                ).fetchone()
                total_marks = sum(q["marks"] for q in questions)
            self._send_json({
                "ok": True,
                "session_id": session_id,
                "questions": questions,
                "paper_label": paper["label"] if paper else "",
                "total_marks": total_marks,
            })
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_mock_submit(self):
        """Batch-grade every answer in a mock session in parallel.
        Body: {session_id, attempts: [{position, answer, time_spent_seconds?}]}."""
        try:
            data = self._read_json()
            session_id = data.get("session_id")
            raw_attempts = data.get("attempts") or []
            if session_id is None:
                self._send_json({"ok": False, "error": "Missing session_id"})
                return
            with connect() as conn:
                rows = conn.execute(
                    """
                    SELECT sq.position, sq.question_id
                    FROM session_questions sq
                    WHERE sq.session_id = ?
                    """,
                    (session_id,),
                ).fetchall()
            qid_by_pos = {r["position"]: r["question_id"] for r in rows}

            jobs: list[tuple[int, int, str, int | None]] = []
            for a in raw_attempts:
                try:
                    pos = int(a.get("position"))
                except (TypeError, ValueError):
                    continue
                qid = qid_by_pos.get(pos)
                if qid is None:
                    continue
                ans = (a.get("answer") or "").strip()
                if not ans:
                    continue  # skip blank answers
                ts = _parse_time_spent(a.get("time_spent_seconds"))
                jobs.append((pos, qid, ans, ts))

            results: dict[int, dict] = {}
            with ThreadPoolExecutor(max_workers=4) as ex:
                futures = {ex.submit(grade_answer, qid, ans): (pos, qid, ans, ts) for (pos, qid, ans, ts) in jobs}
                for fut in futures:
                    pos, qid, ans, ts = futures[fut]
                    try:
                        result = fut.result()
                    except Exception as ge:
                        results[pos] = {"error": str(ge)}
                        continue
                    record_attempt(
                        question_id=qid,
                        session_id=session_id,
                        position=pos,
                        user_answer=ans,
                        grade_result=result,
                        time_spent_seconds=ts,
                    )
                    results[pos] = result

            with connect() as conn:
                conn.execute(
                    "UPDATE sessions SET completed_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (session_id,),
                )
                conn.commit()

            total_awarded = sum(r.get("marks_awarded", 0) for r in results.values() if "marks_awarded" in r)
            total_possible = sum(r.get("total_marks", 0) for r in results.values() if "total_marks" in r)
            self._send_json({
                "ok": True,
                "session_id": session_id,
                "total_awarded": total_awarded,
                "total_possible": total_possible,
                "graded_count": sum(1 for r in results.values() if "marks_awarded" in r),
            })
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_notebook(self, qs: dict):
        try:
            requested = qs.get("subject", [None])[0]
            if requested is not None:
                try:
                    requested = int(requested)
                except ValueError:
                    requested = None
            subject_id = self._resolve_subject_id(requested)
            subjects = _get_subjects()
            if subject_id is None or not subjects:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(_error_html("No subjects found.").encode())
                return
            subject = next((s for s in subjects if s["id"] == subject_id), subjects[0])
            with connect() as conn:
                entries = notebook_html.fetch_entries(conn, subject_id)
            page = notebook_html.render(subject["name"], subject_id, subjects, entries)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())
        except Exception as e:
            self.send_response(500)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(_error_html(f"Notebook error: {e}").encode())

    def _handle_study_submit_stream(self):
        """Stream the grader's output as Server-Sent Events.
        Body: {session_id, position, answer, final_answer?, time_spent_seconds?}."""
        try:
            data = self._read_json()
            session_id = data.get("session_id")
            position = data.get("position")
            answer = data.get("answer", "").strip()
            final_answer = (data.get("final_answer") or "").strip() or None
            time_spent = _parse_time_spent(data.get("time_spent_seconds"))
            if session_id is None or position is None:
                self._send_json({"ok": False, "error": "Missing session_id or position"})
                return
            with connect() as conn:
                row = conn.execute(
                    "SELECT question_id FROM session_questions WHERE session_id = ? AND position = ?",
                    (session_id, position),
                ).fetchone()
            if not row:
                self._send_json({"ok": False, "error": "Question not found in session"})
                return
            question_id = row["question_id"]
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})
            return

        # Switch to SSE response mode
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def emit(obj):
            self.wfile.write(f"data: {json.dumps(obj)}\n\n".encode())
            self.wfile.flush()

        try:
            final_result = None
            for ev in grade_answer_stream(question_id, answer, final_answer):
                if "delta" in ev:
                    emit({"type": "delta", "text": ev["delta"]})
                elif "final" in ev:
                    final_result = ev["final"]
            if final_result is None:
                emit({"type": "error", "message": "No grade produced"})
                return
            record_attempt(
                question_id=question_id,
                session_id=session_id,
                position=position,
                user_answer=answer,
                grade_result=final_result,
                time_spent_seconds=time_spent,
            )
            emit({"type": "final", **final_result})
        except (BrokenPipeError, ConnectionResetError):
            # Client closed the connection mid-grade — benign, stay quiet.
            return
        except Exception as e:
            import traceback
            traceback.print_exc()
            try:
                emit({"type": "error", "message": str(e)})
            except Exception:
                pass

    def _handle_study_consolidate(self):
        try:
            data = self._read_json()
            session_id = data.get("session_id")
            position = data.get("position")
            note = data.get("note", "")
            if session_id is None or position is None:
                self._send_json({"ok": False, "error": "Missing session_id or position"})
                return
            with connect() as conn:
                conn.execute(
                    "UPDATE session_questions SET consolidation = ? "
                    "WHERE session_id = ? AND position = ?",
                    (note, session_id, position),
                )
                conn.commit()
            self._send_json({"ok": True})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_study_flag(self):
        try:
            data = self._read_json()
            question_id = data.get("question_id")
            reason = (data.get("reason") or "").strip()
            flagged = 1 if data.get("flagged", True) else 0
            if question_id is None:
                self._send_json({"ok": False, "error": "Missing question_id"})
                return
            with connect() as conn:
                conn.execute(
                    "UPDATE questions SET flagged = ?, flag_reason = ? WHERE id = ?",
                    (flagged, reason or None, question_id),
                )
                conn.commit()
            self._send_json({"ok": True})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_study_discard(self):
        try:
            data = self._read_json()
            session_id = data.get("session_id")
            if session_id is None:
                self._send_json({"ok": False, "error": "Missing session_id"})
                return
            with connect() as conn:
                conn.execute(
                    "UPDATE sessions SET completed_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (session_id,),
                )
                conn.commit()
            self._send_json({"ok": True})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_study_complete(self, qs: dict):
        try:
            session_id = qs.get("session_id", [None])[0]
            if not session_id:
                self._send_json({"ok": False, "error": "Missing session_id"})
                return
            session_id = int(session_id)
            with connect() as conn:
                # Mark session completed
                conn.execute(
                    "UPDATE sessions SET completed_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (session_id,),
                )
                # Fetch all attempts for this session in original session order
                rows = conn.execute(
                    """
                    SELECT a.question_id, a.user_answer, a.marks_awarded, a.total_marks,
                           a.sm2_grade, a.feedback, sq.position, sq.consolidation,
                           q.text, q.markscheme, q.qnum, q.source, q.figure, q.misconceptions
                    FROM session_questions sq
                    JOIN attempts a ON a.id = sq.attempt_id
                    JOIN questions q ON q.id = sq.question_id
                    WHERE sq.session_id = ?
                    ORDER BY sq.position
                    """,
                    (session_id,),
                ).fetchall()
            attempts = []
            for r in rows:
                misconceptions_val = None
                if r["misconceptions"]:
                    try:
                        misconceptions_val = json.loads(r["misconceptions"])
                    except (json.JSONDecodeError, TypeError):
                        misconceptions_val = None
                attempts.append({
                    "question_id": r["question_id"],
                    "position": r["position"],
                    "text": r["text"],
                    "user_answer": r["user_answer"],
                    "marks_awarded": r["marks_awarded"],
                    "total_marks": r["total_marks"],
                    "sm2_grade": r["sm2_grade"],
                    "feedback": r["feedback"],
                    "markscheme": r["markscheme"] or "",
                    "qnum": r["qnum"] or "",
                    "source": r["source"],
                    "consolidation": r["consolidation"] or "",
                    "figure": json.loads(r["figure"]) if r["figure"] else None,
                    "misconceptions": misconceptions_val,
                })
            self._send_json({"ok": True, "attempts": attempts})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_learn(self, qs: dict):
        """Serve the learn tab page."""
        try:
            from .learn_html import get_learn_html
            
            requested = qs.get("subject", [None])[0]
            if requested is None:
                requested = qs.get("subject_id", [None])[0]
            if requested is not None:
                try:
                    requested = int(requested)
                except ValueError:
                    requested = None
            subject_id = self._resolve_subject_id(requested)
            subjects = _get_subjects()
            if subject_id is None or not subjects:
                self.send_error(404, "No subject found")
                return
            subject = next((s for s in subjects if s["id"] == subject_id), subjects[0])
            
            with connect() as conn:
                all_rows = conn.execute(
                    """
                    SELECT t.id, t.code, t.title, t.content, t.learned, t.depth, t.parent_id,
                           m.score AS mastery_score, m.next_review AS next_review
                    FROM topics t
                    LEFT JOIN mastery m ON m.topic_id = t.id
                    WHERE t.subject_id = ?
                    ORDER BY t.depth, t.code, t.id
                    """,
                    (subject_id,)
                ).fetchall()

                pdfs = conn.execute(
                    "SELECT id, filename, size, last_page FROM pdfs WHERE subject_id = ? ORDER BY uploaded_at DESC",
                    (subject_id,)
                ).fetchall()

                lesson_topic_ids = {
                    r["topic_id"]
                    for r in conn.execute(
                        """
                        SELECT l.topic_id FROM lessons l
                        JOIN topics t ON t.id = l.topic_id
                        WHERE t.subject_id = ?
                        """,
                        (subject_id,),
                    ).fetchall()
                }

            # Build nested tree: depth-0 modules -> depth-1 groups -> depth-2 leaves
            by_id = {}
            for r in all_rows:
                by_id[r["id"]] = {
                    "id": r["id"],
                    "code": r["code"],
                    "title": r["title"],
                    "content": r["content"] or "",
                    "depth": r["depth"],
                    "learned": bool(r["learned"]),
                    "mastery": float(r["mastery_score"] or 0.0),
                    "has_lesson": r["id"] in lesson_topic_ids,
                    "parent_id": r["parent_id"],
                    "children": [],
                }
            roots = []
            for node in by_id.values():
                pid = node["parent_id"]
                if pid and pid in by_id:
                    by_id[pid]["children"].append(node)
                elif node["depth"] == 0:
                    roots.append(node)

            pdf_list = [dict(p) for p in pdfs]
            requested_topic = qs.get("topic", [None])[0]
            try:
                requested_topic = int(requested_topic) if requested_topic else None
            except ValueError:
                requested_topic = None

            page = get_learn_html(
                subject["name"], subject_id, subjects, roots, pdf_list,
                initial_topic_id=requested_topic,
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())
        except Exception as e:
            self.send_error(500, str(e))

    def _build_topic_resources(self, content: str) -> str:
        """Build HTML links for topic resources from content field."""
        if not content:
            return ""
        
        from .dashboard import _parse_textbook_refs, _feynman_url
        
        refs = _parse_textbook_refs(content)
        links = []
        
        if refs.get("feynman"):
            url = _feynman_url(refs["feynman"])
            if url:
                links.append(f'<a href="{url}" target="_blank">Feynman Lectures</a>')
        
        if refs.get("hrk"):
            links.append(f'<span>HRK Ch. {refs["hrk"]}</span>')
        
        if refs.get("riley"):
            links.append(f'<span>Riley {refs["riley"]}</span>')
        
        if refs.get("sadri"):
            links.append(f'<span>Sadri {refs["sadri"]}</span>')
        
        if refs.get("boas"):
            links.append(f'<span>Boas {refs["boas"]}</span>')
        
        return " | ".join(links)

    def _handle_static(self, path: str):
        """Serve static files from /static directory."""
        try:
            # Remove leading /static/
            file_path = path[8:]  # Remove "/static/"
            static_dir = config.ROOT / "static"
            full_path = static_dir / file_path
            
            if not full_path.exists():
                self.send_error(404, "File not found")
                return
            
            # Determine content type
            if file_path.endswith(".css"):
                content_type = "text/css"
            elif file_path.endswith(".js"):
                content_type = "application/javascript"
            else:
                content_type = "application/octet-stream"
            
            with open(full_path, "rb") as f:
                content = f.read()
            
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_learn_topics(self, qs: dict):
        """Get all topics for a subject with learned status."""
        try:
            requested = qs.get("subject_id", [None])[0]
            if requested is not None:
                try:
                    requested = int(requested)
                except ValueError:
                    requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject found"})
                return
            
            with connect() as conn:
                topics = conn.execute(
                    """
                    SELECT t.id, t.code, t.title, t.content, t.learned,
                           p.code as parent_code, p.title as parent_title
                    FROM topics t
                    LEFT JOIN topics p ON t.parent_id = p.id
                    WHERE t.subject_id = ? AND t.depth = 2
                    ORDER BY p.code, t.code
                    """,
                    (subject_id,)
                ).fetchall()
            
            topic_list = []
            for t in topics:
                resources = self._build_topic_resources(t["content"])
                topic_list.append({
                    "id": t["id"],
                    "title": t["title"],
                    "module": t["parent_title"] or "Other",
                    "learned": t["learned"],
                    "resources": resources
                })
            
            self._send_json({"ok": True, "topics": topic_list})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_learn_toggle(self):
        """Toggle learned status for a topic."""
        try:
            data = self._read_json()
            topic_id = data.get("topic_id")
            learned = data.get("learned", False)
            
            if topic_id is None:
                self._send_json({"ok": False, "error": "Missing topic_id"})
                return
            
            with connect() as conn:
                conn.execute(
                    "UPDATE topics SET learned = ? WHERE id = ?",
                    (1 if learned else 0, topic_id)
                )
                conn.commit()
            
            self._send_json({"ok": True})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_mark_learned(self):
        """Batch toggle the 'learned' (already-known → skip) flag for many topics.

        Unlike single-topic /api/learn/toggle, this is used by the Study-tab picker
        to mark a selection at once. The flag is separate from mastery.score: learned
        topics are reported as mastered and dropped from auto-selection/recall, but
        the earned score is untouched, so unmarking restores it."""
        try:
            data = self._read_json() or {}
            raw = data.get("topic_ids") or []
            learned = 1 if data.get("learned", True) else 0
            ids: list[int] = []
            for t in raw:
                try:
                    ids.append(int(t))
                except (TypeError, ValueError):
                    pass
            if not ids:
                self._send_json({"ok": False, "error": "No topic_ids"})
                return
            placeholders = ",".join("?" * len(ids))
            with connect() as conn:
                conn.execute(
                    f"UPDATE topics SET learned = ? WHERE id IN ({placeholders})",
                    (learned, *ids),
                )
                conn.commit()
            self._send_json({"ok": True, "updated": len(ids), "learned": bool(learned)})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_learn_pdfs(self, qs: dict):
        """Get all PDFs for a subject."""
        try:
            requested = qs.get("subject_id", [None])[0]
            if requested is not None:
                try:
                    requested = int(requested)
                except ValueError:
                    requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject found"})
                return
            
            with connect() as conn:
                pdfs = conn.execute(
                    "SELECT id, filename, size, uploaded_at FROM pdfs WHERE subject_id = ? ORDER BY uploaded_at DESC",
                    (subject_id,)
                ).fetchall()
            
            pdf_list = [dict(p) for p in pdfs]
            self._send_json({"ok": True, "pdfs": pdf_list})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_learn_upload_pdf(self):
        """Upload PDF files for a subject."""
        try:
            content_type = self.headers.get("Content-Type", "")
            if "multipart/form-data" not in content_type:
                self._send_json({"ok": False, "error": "Expected multipart/form-data"})
                return
            
            # Parse multipart form data manually (cgi module removed in Python 3.13)
            import email.parser
            from email import policy
            
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length > MAX_UPLOAD_BYTES:
                self._send_json({
                    "ok": False,
                    "error": f"Upload too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)",
                })
                return
            body = self.rfile.read(content_length)
            
            # Parse boundary from content-type
            boundary = None
            for part in content_type.split(";"):
                part = part.strip()
                if part.startswith("boundary="):
                    boundary = part[9:].strip('"')
                    break
            
            if not boundary:
                self._send_json({"ok": False, "error": "No boundary in content-type"})
                return
            
            # Split by boundary
            parts = body.split(f"--{boundary}".encode())
            
            subject_id = None
            uploaded = []
            
            for part in parts[1:]:  # Skip first empty part
                if part.strip() == b"--" or not part.strip():
                    continue
                
                # Split headers and content
                if b"\r\n\r\n" in part:
                    headers_bytes, content = part.split(b"\r\n\r\n", 1)
                else:
                    continue
                
                # Parse headers
                headers_str = headers_bytes.decode("utf-8", errors="ignore")
                
                # Extract field name and filename
                field_name = None
                filename = None
                for line in headers_str.split("\r\n"):
                    if line.lower().startswith("content-disposition:"):
                        # Parse content-disposition
                        for param in line.split(";"):
                            param = param.strip()
                            if param.startswith("name="):
                                field_name = param[5:].strip('"')
                            elif param.startswith("filename="):
                                filename = param[9:].strip('"')
                
                # Remove trailing boundary marker from content
                if content.endswith(b"\r\n"):
                    content = content[:-2]
                
                if field_name == "subject_id":
                    subject_id = int(content.decode("utf-8").strip())
                elif field_name == "pdfs" and filename:
                    if subject_id is None:
                        continue

                    # Sanitize: strip any directory components to block path traversal
                    # (e.g. "../../etc/passwd"), and only accept PDFs.
                    safe_name = Path(filename).name
                    if not safe_name or not safe_name.lower().endswith(".pdf"):
                        continue

                    # Create PDF directory
                    pdf_dir = config.DATA_DIR / "pdfs" / str(subject_id)
                    pdf_dir.mkdir(parents=True, exist_ok=True)

                    # Save file
                    filepath = pdf_dir / safe_name
                    with open(filepath, "wb") as f:
                        f.write(content)

                    # Get file size
                    size = filepath.stat().st_size

                    # Insert into database
                    with connect() as conn:
                        conn.execute(
                            "INSERT INTO pdfs (subject_id, filename, filepath, size) VALUES (?, ?, ?, ?)",
                            (subject_id, safe_name, str(filepath), size)
                        )
                        conn.commit()

                    uploaded.append(safe_name)
            
            if subject_id is None:
                self._send_json({"ok": False, "error": "Missing subject_id"})
                return
            
            self._send_json({"ok": True, "uploaded": uploaded})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_review(self, qs: dict):
        try:
            from .review_html import get_review_html
            from datetime import date, timedelta
            requested = qs.get("subject", [None])[0] or qs.get("subject_id", [None])[0]
            try:
                requested = int(requested) if requested else None
            except ValueError:
                requested = None
            subject_id = self._resolve_subject_id(requested)
            subjects = _get_subjects()
            if subject_id is None or not subjects:
                self.send_error(404, "No subject found")
                return
            subject = next((s for s in subjects if s["id"] == subject_id), subjects[0])

            with connect() as conn:
                rows = conn.execute(
                    """
                    SELECT t.id AS topic_id, t.title, m.next_review, m.ease, m.interval_days
                    FROM mastery m JOIN topics t ON t.id = m.topic_id
                    WHERE t.subject_id = ? AND m.next_review IS NOT NULL
                    """,
                    (subject_id,),
                ).fetchall()

            today = date.today()
            in_seven = today + timedelta(days=7)
            due = {"overdue": [], "today": [], "this_week": []}
            for r in rows:
                try:
                    nr = date.fromisoformat((r["next_review"] or "").split("T")[0])
                except ValueError:
                    continue
                item = {
                    "topic_id": r["topic_id"],
                    "title": r["title"],
                    "next_review": nr.isoformat(),
                    "ease": r["ease"] or 2.5,
                    "interval_days": r["interval_days"] or 0,
                }
                if nr < today:
                    due["overdue"].append(item)
                elif nr == today:
                    due["today"].append(item)
                elif nr <= in_seven:
                    due["this_week"].append(item)
            for k in due:
                due[k].sort(key=lambda x: x["next_review"])

            from . import practice as _practice
            practice_due = _practice.due_items(subject_id, limit=40)

            page = get_review_html(subject["name"], subject_id, subjects, due, practice_due)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_review_mark(self):
        """Bump next_review forward without a session — equivalent to a 'soft' SM-2 review."""
        try:
            from datetime import date, timedelta
            data = self._read_json() or {}
            topic_id = int(data.get("topic_id"))
            with connect() as conn:
                row = conn.execute(
                    "SELECT interval_days, ease FROM mastery WHERE topic_id = ?",
                    (topic_id,),
                ).fetchone()
                if not row:
                    self._send_json({"ok": False, "error": "No mastery row"})
                    return
                new_interval = max(int(row["interval_days"] or 0) + 1, 3)
                next_review = (date.today() + timedelta(days=new_interval)).isoformat()
                conn.execute(
                    "UPDATE mastery SET interval_days = ?, next_review = ?, last_reviewed = ? WHERE topic_id = ?",
                    (new_interval, next_review, date.today().isoformat(), topic_id),
                )
                conn.commit()
            self._send_json({"ok": True, "next_review": next_review})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_settings_page(self):
        try:
            from .settings_html import get_settings_html
            with connect() as conn:
                rows = conn.execute("SELECT key, value FROM settings").fetchall()
            values = {r["key"]: r["value"] for r in rows}
            page = get_settings_html(values)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_settings_get(self):
        try:
            with connect() as conn:
                rows = conn.execute("SELECT key, value FROM settings").fetchall()
            self._send_json({"ok": True, "values": {r["key"]: r["value"] for r in rows}})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_settings_save(self):
        try:
            data = self._read_json() or {}
            with connect() as conn:
                for k, v in data.items():
                    conn.execute(
                        "INSERT INTO settings(key, value) VALUES(?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (str(k), str(v)),
                    )
                conn.commit()
            self._send_json({"ok": True})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_worklog_get(self):
        try:
            with connect() as conn:
                rows = conn.execute("SELECT day, seconds FROM study_time ORDER BY day").fetchall()
            self._send_json({"ok": True, "days": {r["day"]: r["seconds"] for r in rows}})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_worklog_log(self):
        try:
            data = self._read_json() or {}
            day = str(data.get("day") or "").strip()
            seconds = int(data.get("seconds") or 0)
            if not day or seconds <= 0:
                self._send_json({"ok": False, "error": "day and positive seconds required"})
                return
            with connect() as conn:
                conn.execute(
                    "INSERT INTO study_time(day, seconds, updated_at) VALUES(?, ?, CURRENT_TIMESTAMP) "
                    "ON CONFLICT(day) DO UPDATE SET seconds = seconds + excluded.seconds, updated_at = CURRENT_TIMESTAMP",
                    (day, seconds),
                )
                row = conn.execute("SELECT seconds FROM study_time WHERE day = ?", (day,)).fetchone()
                conn.commit()
            self._send_json({"ok": True, "day": day, "seconds": row["seconds"] if row else seconds})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_export_page(self, qs: dict):
        requested = qs.get("subject", [None])[0]
        try:
            subj_id = int(requested) if requested else (self._resolve_subject_id(None) or 0)
        except ValueError:
            subj_id = self._resolve_subject_id(None) or 0
        page = f"""<!DOCTYPE html><html><head><meta charset="UTF-8"><title>Export — UniPhys</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600&display=swap" rel="stylesheet">
<style>
*, *::before, *::after {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ font-family:'Inter',sans-serif; background:#0a0a0a; color:#e4e4e7;
    min-height:100vh; padding:40px 24px; line-height:1.55; }}
.container {{ max-width:560px; margin:0 auto; }}
h1 {{ font-size:20px; font-weight:600; margin-bottom:8px; }}
p.lead {{ color:#71717a; font-size:13px; margin-bottom:24px; }}
.row {{ background:rgba(255,255,255,0.02); border:1px solid rgba(255,255,255,0.06);
    border-radius:8px; padding:14px 16px; margin-bottom:10px;
    display:flex; justify-content:space-between; align-items:center; gap:12px; }}
.row h3 {{ font-size:14px; font-weight:600; }}
.row p {{ font-size:12px; color:#71717a; margin-top:2px; }}
.btn {{ display:inline-flex; align-items:center; padding:8px 14px; border-radius:6px;
    border:1px solid #6366f1; background:#6366f1; color:#fff; font-size:13px;
    font-family:inherit; text-decoration:none; }}
.nav {{ margin-top:24px; }}
.nav a {{ color:#71717a; font-size:12px; margin-right:14px; text-decoration:none; }}
.nav a:hover {{ color:#e4e4e7; }}
</style></head><body>
<div class="container">
<h1>Export</h1>
<p class="lead">Download your study data. Use these for backups or to migrate to another machine.</p>
<div class="row"><div><h3>Database</h3><p>Full SQLite file (topics, attempts, mastery, lessons, formulas).</p></div>
    <a class="btn" href="/export/db">Download .db</a></div>
<div class="row"><div><h3>Notes (Markdown)</h3><p>All consolidation notes grouped by topic.</p></div>
    <a class="btn" href="/export/notes?subject={subj_id}">Download .md</a></div>
<div class="row"><div><h3>Progress (JSON)</h3><p>Attempts, mastery scores, lesson cache.</p></div>
    <a class="btn" href="/export/progress?subject={subj_id}">Download .json</a></div>
<div class="nav">
    <a href="/">Dashboard</a> <a href="/learn">Learn</a>
    <a href="/study">Study</a> <a href="/review">Review</a>
    <a href="/settings">Settings</a>
</div>
</div></body></html>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(page.encode())

    def _handle_export_db(self):
        try:
            from .config import DB_PATH
            data = Path(DB_PATH).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/x-sqlite3")
            self.send_header("Content-Disposition", 'attachment; filename="studybot.db"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_export_notes(self, qs: dict):
        try:
            requested = qs.get("subject", [None])[0]
            try:
                requested = int(requested) if requested else None
            except ValueError:
                requested = None
            subject_id = self._resolve_subject_id(requested)
            with connect() as conn:
                rows = conn.execute(
                    """
                    SELECT t.title AS topic_title, t.code,
                           sq.consolidation, s.completed_at, q.text
                    FROM session_questions sq
                    JOIN questions q ON q.id = sq.question_id
                    JOIN sessions s ON s.id = sq.session_id
                    LEFT JOIN question_topics qt ON qt.question_id = q.id
                    LEFT JOIN topics t ON t.id = qt.topic_id
                    WHERE s.subject_id = ? AND sq.consolidation IS NOT NULL AND sq.consolidation != ''
                    ORDER BY t.code, s.completed_at
                    """,
                    (subject_id,),
                ).fetchall()
            grouped: dict[str, list] = {}
            for r in rows:
                key = f"{r['code'] or ''} {r['topic_title'] or 'Untagged'}".strip()
                grouped.setdefault(key, []).append(r)
            buf = ["# UniPhys consolidation notes\n"]
            for topic in sorted(grouped):
                buf.append(f"\n## {topic}\n")
                for r in grouped[topic]:
                    when = (r["completed_at"] or "").split("T")[0]
                    buf.append(f"\n**{when}** — _{(r['text'] or '')[:160]}_\n\n{r['consolidation']}\n")
            body = "".join(buf).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="uniphys-notes.md"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_export_progress(self, qs: dict):
        try:
            requested = qs.get("subject", [None])[0]
            try:
                requested = int(requested) if requested else None
            except ValueError:
                requested = None
            subject_id = self._resolve_subject_id(requested)
            with connect() as conn:
                attempts = [dict(r) for r in conn.execute(
                    """
                    SELECT a.* FROM attempts a
                    JOIN questions q ON q.id = a.question_id
                    WHERE q.subject_id = ?
                    """,
                    (subject_id,)).fetchall()]
                mastery = [dict(r) for r in conn.execute(
                    """
                    SELECT m.* FROM mastery m
                    JOIN topics t ON t.id = m.topic_id
                    WHERE t.subject_id = ?
                    """,
                    (subject_id,)).fetchall()]
                lessons = [dict(r) for r in conn.execute(
                    """
                    SELECT l.* FROM lessons l
                    JOIN topics t ON t.id = l.topic_id
                    WHERE t.subject_id = ?
                    """,
                    (subject_id,)).fetchall()]
            payload = json.dumps({
                "subject_id": subject_id,
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "attempts": attempts,
                "mastery": mastery,
                "lessons": lessons,
            }, indent=2).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="uniphys-progress.json"')
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_search(self, qs: dict):
        """Global search across topics, lessons, formulas, notes, questions, PDFs."""
        try:
            q = (qs.get("q", [""])[0] or "").strip()
            if not q:
                self._send_json({"ok": True, "groups": {}})
                return
            requested = qs.get("subject", [None])[0] or qs.get("subject_id", [None])[0]
            try:
                requested = int(requested) if requested else None
            except ValueError:
                requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return

            like = f"%{q}%"
            groups: dict[str, list] = {}

            with connect() as conn:
                rows = conn.execute(
                    """
                    SELECT id, title, code FROM topics
                    WHERE subject_id = ? AND (title LIKE ? OR content LIKE ? OR code LIKE ?)
                    LIMIT 8
                    """,
                    (subject_id, like, like, like),
                ).fetchall()
                if rows:
                    groups["topics"] = [
                        {"title": f"{r['code']} {r['title']}", "url": f"/learn?subject={subject_id}&topic={r['id']}", "snippet": ""}
                        for r in rows
                    ]

                rows = conn.execute(
                    """
                    SELECT l.topic_id, t.title, t.code,
                           substr(l.concept_md, 1, 140) AS snippet
                    FROM lessons l JOIN topics t ON t.id = l.topic_id
                    WHERE t.subject_id = ? AND (l.concept_md LIKE ? OR l.worked_examples_md LIKE ?)
                    LIMIT 8
                    """,
                    (subject_id, like, like),
                ).fetchall()
                if rows:
                    groups["lessons"] = [
                        {"title": f"{r['code']} {r['title']}", "url": f"/learn?subject={subject_id}&topic={r['topic_id']}", "snippet": r["snippet"] or ""}
                        for r in rows
                    ]

                rows = conn.execute(
                    """
                    SELECT f.id, f.topic_id, f.name, f.latex, t.title
                    FROM formulas f JOIN topics t ON t.id = f.topic_id
                    WHERE t.subject_id = ? AND (f.name LIKE ? OR f.latex LIKE ? OR f.vars_json LIKE ?)
                    LIMIT 8
                    """,
                    (subject_id, like, like, like),
                ).fetchall()
                if rows:
                    groups["formulas"] = [
                        {"title": r["name"], "url": f"/formulas?subject={subject_id}#f{r['id']}", "snippet": r["title"]}
                        for r in rows
                    ]

                rows = conn.execute(
                    """
                    SELECT sq.session_id, sq.consolidation, q.text
                    FROM session_questions sq
                    JOIN questions q ON q.id = sq.question_id
                    JOIN sessions s ON s.id = sq.session_id
                    WHERE s.subject_id = ? AND sq.consolidation IS NOT NULL AND sq.consolidation LIKE ?
                    ORDER BY s.completed_at DESC
                    LIMIT 8
                    """,
                    (subject_id, like),
                ).fetchall()
                if rows:
                    groups["notes"] = [
                        {"title": (r["consolidation"] or "")[:80], "url": f"/notebook?subject={subject_id}", "snippet": (r["text"] or "")[:120]}
                        for r in rows
                    ]

                rows = conn.execute(
                    """
                    SELECT id, qnum, substr(text, 1, 140) AS snippet
                    FROM questions
                    WHERE subject_id = ? AND text LIKE ?
                    ORDER BY created_at DESC
                    LIMIT 8
                    """,
                    (subject_id, like),
                ).fetchall()
                if rows:
                    groups["questions"] = [
                        {"title": f"Q {r['qnum'] or r['id']}", "url": f"/study?subject={subject_id}", "snippet": r["snippet"] or ""}
                        for r in rows
                    ]

                rows = conn.execute(
                    "SELECT id, filename FROM pdfs WHERE subject_id = ? AND filename LIKE ? LIMIT 8",
                    (subject_id, like),
                ).fetchall()
                if rows:
                    groups["pdfs"] = [
                        {"title": r["filename"], "url": f"/learn?subject={subject_id}", "snippet": ""}
                        for r in rows
                    ]

            self._send_json({"ok": True, "groups": groups})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_roadmap(self, qs: dict):
        try:
            from .roadmap_html import get_roadmap_html
            from datetime import date, timedelta

            requested = qs.get("subject", [None])[0] or qs.get("subject_id", [None])[0]
            try:
                requested = int(requested) if requested else None
            except ValueError:
                requested = None
            subject_id = self._resolve_subject_id(requested)
            subjects = _get_subjects()
            if subject_id is None or not subjects:
                self.send_error(404, "No subject found")
                return
            subject = next((s for s in subjects if s["id"] == subject_id), subjects[0])

            with connect() as conn:
                module_rows = conn.execute(
                    "SELECT id, code, title FROM topics WHERE subject_id = ? AND depth = 0 ORDER BY code",
                    (subject_id,),
                ).fetchall()

                leaf_rows = conn.execute(
                    """
                    SELECT t.id, t.title, t.code, t.parent_id,
                           m.score AS score, m.next_review,
                           pg.parent_id AS module_id
                    FROM topics t
                    LEFT JOIN mastery m ON m.topic_id = t.id
                    LEFT JOIN topics pg ON pg.id = t.parent_id
                    WHERE t.subject_id = ? AND t.depth = 2
                    """,
                    (subject_id,),
                ).fetchall()

            module_titles = {m["id"]: m["code"] + (" — " + m["title"].split(" — ")[-1] if " — " in m["title"] else "") for m in module_rows}

            mod_stats: dict[int, dict] = {
                m["id"]: {"name": module_titles[m["id"]], "mastered": 0, "in_progress": 0, "not_started": 0, "total": 0, "scores": []}
                for m in module_rows
            }
            for r in leaf_rows:
                mid = r["module_id"]
                if mid not in mod_stats:
                    continue
                s = float(r["score"] or 0.0)
                mod_stats[mid]["total"] += 1
                mod_stats[mid]["scores"].append(s)
                if s >= 0.7:
                    mod_stats[mid]["mastered"] += 1
                elif s > 0:
                    mod_stats[mid]["in_progress"] += 1
                else:
                    mod_stats[mid]["not_started"] += 1

            modules = []
            for mid, stats in mod_stats.items():
                avg = (sum(stats["scores"]) / len(stats["scores"]) * 100) if stats["scores"] else 0.0
                modules.append({
                    "id": mid,
                    "name": stats["name"],
                    "mastered": stats["mastered"],
                    "in_progress": stats["in_progress"],
                    "not_started": stats["not_started"],
                    "total": stats["total"],
                    "mastery_pct": avg,
                })
            modules.sort(key=lambda m: m["mastery_pct"])  # weakest first

            # 5 weakest leaves with any score (skip not-started so we recommend "almost there")
            weakest_candidates = sorted(
                [r for r in leaf_rows if (r["score"] or 0) > 0],
                key=lambda r: r["score"] or 0,
            )[:5]
            weakest = [
                {
                    "topic_id": r["id"],
                    "title": r["title"],
                    "mastery_pct": (r["score"] or 0) * 100,
                    "module": module_titles.get(r["module_id"], ""),
                }
                for r in weakest_candidates
            ]

            today = date.today()
            in_seven = today + timedelta(days=7)
            review_groups = {"overdue": [], "today": [], "this_week": []}
            for r in leaf_rows:
                nr = r["next_review"]
                if not nr:
                    continue
                try:
                    nr_date = date.fromisoformat((nr or "").split("T")[0])
                except ValueError:
                    continue
                item = {"topic_id": r["id"], "title": r["title"], "next_review": nr_date.isoformat()}
                if nr_date < today:
                    review_groups["overdue"].append(item)
                elif nr_date == today:
                    review_groups["today"].append(item)
                elif nr_date <= in_seven:
                    review_groups["this_week"].append(item)
            for k in review_groups:
                review_groups[k].sort(key=lambda x: x["next_review"])

            from . import practice as _practice
            practice_counts = _practice.counts_by_kind(subject_id)
            page = get_roadmap_html(subject["name"], subject_id, subjects, modules, weakest, review_groups, practice_counts)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_formulas(self, qs: dict):
        try:
            from .formulas_html import get_formulas_html
            requested = qs.get("subject", [None])[0] or qs.get("subject_id", [None])[0]
            try:
                requested = int(requested) if requested else None
            except ValueError:
                requested = None
            subject_id = self._resolve_subject_id(requested)
            subjects = _get_subjects()
            if subject_id is None or not subjects:
                self.send_error(404, "No subject found")
                return
            subject = next((s for s in subjects if s["id"] == subject_id), subjects[0])

            with connect() as conn:
                rows = conn.execute(
                    """
                    SELECT f.id, f.topic_id, f.name, f.latex, f.vars_json,
                           t.title AS topic_title, t.code AS topic_code,
                           pg.title AS group_title, pm.code AS module_code
                    FROM formulas f
                    JOIN topics t ON t.id = f.topic_id
                    LEFT JOIN topics pg ON pg.id = t.parent_id
                    LEFT JOIN topics pm ON pm.id = pg.parent_id
                    WHERE t.subject_id = ?
                    ORDER BY pm.code, pg.code, t.code, f.id
                    """,
                    (subject_id,),
                ).fetchall()

            formulas = []
            for r in rows:
                vars_obj = {}
                try:
                    vars_obj = json.loads(r["vars_json"] or "{}")
                except Exception:
                    pass
                formulas.append({
                    "id": r["id"],
                    "topic_id": r["topic_id"],
                    "topic_title": r["topic_title"],
                    "module": r["module_code"] or r["group_title"] or "Other",
                    "name": r["name"],
                    "latex": r["latex"],
                    "vars": vars_obj,
                })

            page = get_formulas_html(subject["name"], subject_id, subjects, formulas)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_formulas_api(self, qs: dict):
        try:
            requested = qs.get("subject", [None])[0] or qs.get("subject_id", [None])[0]
            try:
                requested = int(requested) if requested else None
            except ValueError:
                requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return
            with connect() as conn:
                rows = conn.execute(
                    """
                    SELECT f.id, f.topic_id, f.name, f.latex, f.vars_json,
                           t.title AS topic_title,
                           pg.title AS group_title, pm.code AS module_code
                    FROM formulas f
                    JOIN topics t ON t.id = f.topic_id
                    LEFT JOIN topics pg ON pg.id = t.parent_id
                    LEFT JOIN topics pm ON pm.id = pg.parent_id
                    WHERE t.subject_id = ?
                    ORDER BY pm.code, t.code, f.id
                    """,
                    (subject_id,),
                ).fetchall()
            out = []
            for r in rows:
                try:
                    vars_obj = json.loads(r["vars_json"] or "{}")
                except Exception:
                    vars_obj = {}
                out.append({
                    "id": r["id"],
                    "topic_id": r["topic_id"],
                    "topic_title": r["topic_title"],
                    "module": r["module_code"] or r["group_title"] or "Other",
                    "name": r["name"],
                    "latex": r["latex"],
                    "vars": vars_obj,
                    "symbols": " ".join(vars_obj.keys()) if isinstance(vars_obj, dict) else "",
                })
            self._send_json({"ok": True, "formulas": out})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    # ---------- SPA data endpoints (JSON for the React front end) ----------

    def _resolve_subject_qs(self, qs: dict) -> int | None:
        requested = qs.get("subject", [None])[0] or qs.get("subject_id", [None])[0]
        try:
            requested = int(requested) if requested else None
        except ValueError:
            requested = None
        return self._resolve_subject_id(requested)

    def _handle_dashboard_api(self, qs: dict):
        """Overall mastery, stat strip, accuracy trend, module coverage, recent attempts."""
        try:
            subject_id = self._resolve_subject_qs(qs)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return
            with connect() as conn:
                stats = _get_subject_stats(conn, subject_id)
                tree = _get_topic_tree(conn, subject_id)
                recent_rows = _get_recent_attempts(conn, subject_id, 15)
                papers = conn.execute(
                    "SELECT COUNT(*) AS n FROM papers WHERE subject_id = ?", (subject_id,)
                ).fetchone()["n"]
                trend_rows = conn.execute(
                    """
                    SELECT a.marks_awarded, a.total_marks
                    FROM attempts a JOIN questions q ON q.id = a.question_id
                    WHERE q.subject_id = ? AND a.total_marks > 0
                    ORDER BY a.answered_at ASC
                    """,
                    (subject_id,),
                ).fetchall()

            def leaves_of(node):
                if not node.get("children"):
                    return [node]
                out = []
                for c in node["children"]:
                    out.extend(leaves_of(c))
                return out

            def leaf_dict(n):
                refs = _parse_textbook_refs(n.get("content"))
                return {
                    "id": n["id"],
                    "code": n.get("code"),
                    "title": n["title"],
                    "score": round(n.get("score", 0.0) or 0.0, 4),
                    "mode": refs.get("mode") or "computational",
                }

            modules = []
            for mod in tree:
                groups, direct = [], []
                for child in mod.get("children", []):
                    if child.get("children"):
                        groups.append({"title": child["title"], "leaves": [leaf_dict(l) for l in leaves_of(child)]})
                    else:
                        direct.append(leaf_dict(child))
                if direct:
                    groups.append({"title": "Topics", "leaves": direct})
                modules.append({
                    "id": mod["id"], "code": mod.get("code"), "title": mod["title"],
                    "avg": round(_compute_group_avg(mod), 4), "groups": groups,
                })

            recent = []
            for r in recent_rows:
                total = r["total_marks"] or 0
                marks = r["marks_awarded"] or 0
                ratio = (marks / total) if total else 0
                result = "CORRECT" if ratio >= 0.8 else "PARTIAL" if ratio > 0 else "INCORRECT"
                topic = (r["topics"] or "").split(" | ")[0] if r["topics"] else "—"
                src = r["source"] or ""
                if r["qnum"]:
                    src = (src + " " + str(r["qnum"])).strip()
                recent.append({
                    "result": result, "marks": marks, "total": total, "topic": topic,
                    "source": src or "Generated", "time": _format_time(r["time_spent_seconds"]),
                    "date": (r["answered_at"] or "")[:10], "question": r["question_text"] or "",
                    "answer": r["user_answer"] or "", "feedback": r["feedback"] or "",
                    "sm2": _sm2_label(r["sm2_grade"]) if r["sm2_grade"] is not None else "",
                    "tags": [],
                })

            trend = []
            if trend_rows:
                cum_m = cum_t = 0
                series = []
                for tr in trend_rows:
                    cum_m += tr["marks_awarded"] or 0
                    cum_t += tr["total_marks"] or 0
                    series.append(round(100 * cum_m / cum_t, 1) if cum_t else 0)
                n = len(series)
                if n <= 14:
                    trend = series
                else:
                    step = n / 14.0
                    trend = [series[min(int(i * step), n - 1)] for i in range(14)]

            self._send_json({
                "ok": True,
                "overall_pct": round(stats["avg_mastery_pct"]),
                "spec_points": stats["leaf_total"],
                "attempted": stats["attempted"],
                "questions_answered": stats["attempt_count"],
                "accuracy": round(stats["accuracy"]),
                "past_papers": papers,
                "trend": trend,
                "modules": modules,
                "recent": recent,
            })
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_notebook_api(self, qs: dict):
        """Consolidation notes grouped by topic."""
        try:
            subject_id = self._resolve_subject_qs(qs)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return
            from . import notebook_html
            with connect() as conn:
                entries = notebook_html.fetch_entries(conn, subject_id)
            groups, order = {}, []
            for e in entries:
                code = e.get("first_topic_code") or "—"
                title = e.get("first_topic_title") or "Other"
                key = (code, title)
                if key not in groups:
                    groups[key] = {"code": code, "title": title, "notes": []}
                    order.append(key)
                misc = []
                raw = e.get("misconceptions")
                if raw:
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, list):
                            misc = [str(m) for m in parsed]
                    except (json.JSONDecodeError, TypeError):
                        pass
                src = e.get("source") or ""
                if e.get("qnum"):
                    src = (src + " " + str(e["qnum"])).strip()
                groups[key]["notes"].append({
                    "marks": e.get("marks_awarded"), "total": e.get("total_marks"),
                    "source": src, "date": (e.get("answered_at") or "")[:10],
                    "question": (e.get("qtext") or "").strip(),
                    "body": e.get("consolidation") or "", "misconceptions": misc,
                })
            self._send_json({"ok": True, "groups": [groups[k] for k in order]})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_roadmap_api(self, qs: dict):
        """Module ribbons (weakest-first, with leaves), weakest topics, recall queue, practice counts."""
        try:
            from datetime import date, timedelta
            subject_id = self._resolve_subject_qs(qs)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return
            with connect() as conn:
                module_rows = conn.execute(
                    "SELECT id, code, title FROM topics WHERE subject_id = ? AND depth = 0 ORDER BY code",
                    (subject_id,),
                ).fetchall()
                leaf_rows = conn.execute(
                    """
                    SELECT t.id, t.title, t.code, t.parent_id, t.learned,
                           m.score AS score, m.next_review,
                           pg.parent_id AS module_id
                    FROM topics t
                    LEFT JOIN mastery m ON m.topic_id = t.id
                    LEFT JOIN topics pg ON pg.id = t.parent_id
                    WHERE t.subject_id = ? AND t.depth = 2
                    """,
                    (subject_id,),
                ).fetchall()

            module_titles = {m["id"]: m["code"] + (" — " + m["title"].split(" — ")[-1] if " — " in m["title"] else "") for m in module_rows}
            mod_stats = {m["id"]: {"id": m["id"], "code": m["code"], "name": module_titles[m["id"]],
                                   "mastered": 0, "in_progress": 0, "not_started": 0, "total": 0,
                                   "scores": [], "leaves": []} for m in module_rows}
            for r in leaf_rows:
                mid = r["module_id"]
                if mid not in mod_stats:
                    continue
                learned = bool(r["learned"])
                # Topics the user marked "already learned" count as fully mastered for
                # planning, regardless of their (untouched) earned score.
                s = 1.0 if learned else float(r["score"] or 0.0)
                st = mod_stats[mid]
                st["total"] += 1
                st["scores"].append(s)
                if s >= 0.7:
                    st["mastered"] += 1
                elif s > 0:
                    st["in_progress"] += 1
                else:
                    st["not_started"] += 1
                st["leaves"].append({"topic_id": r["id"], "title": r["title"], "code": r["code"], "score": round(s, 4), "learned": learned})

            from .daily import UNIPHYS_MODULE_PRIORITY
            credits_map = _uniphys_credits()

            def _tier(code):
                """Semantic importance band + curriculum weight from the priority map.
                Foundational maths first, then core physics, then later/optional.
                (DB codes are upper-case; the map keys are lower-case.)"""
                prefix = code.split("-")[0].split("/")[0].lower()
                w = UNIPHYS_MODULE_PRIORITY.get(prefix)
                if w is None:
                    return ("core", 1, 0.0)  # unknown subjects: neutral, weakest-first
                if w >= 1.0:
                    return ("foundational", 0, w)
                if w >= 0.3:
                    return ("core", 1, w)
                return ("later", 2, w)

            modules = []
            for st in mod_stats.values():
                avg = (sum(st["scores"]) / len(st["scores"])) if st["scores"] else 0.0
                st["leaves"].sort(key=lambda l: l["score"])
                tier, band, weight = _tier(st["code"])
                modules.append({
                    "id": st["id"], "code": st["code"], "name": st["name"],
                    "mastered": st["mastered"], "in_progress": st["in_progress"],
                    "not_started": st["not_started"], "total": st["total"],
                    "mastery_pct": round(avg * 100, 1), "tier": tier,
                    "credits": credits_map.get(st["code"]), "leaves": st["leaves"],
                    "_band": band, "_w": weight,
                })
            # Foundational maths pinned on top; weakest-first within each band.
            modules.sort(key=lambda m: (m["_band"], m["mastery_pct"], -m["_w"]))
            for m in modules:
                del m["_band"], m["_w"]

            weakest = [
                {"topic_id": r["id"], "title": r["title"], "mastery_pct": round((r["score"] or 0) * 100, 1),
                 "module": module_titles.get(r["module_id"], "")}
                for r in sorted([r for r in leaf_rows if (r["score"] or 0) > 0 and not r["learned"]], key=lambda r: r["score"] or 0)[:5]
            ]

            today = date.today()
            in_seven = today + timedelta(days=7)
            review_groups = {"overdue": [], "today": [], "this_week": []}
            for r in leaf_rows:
                nr = r["next_review"]
                if not nr or r["learned"]:
                    continue
                try:
                    nr_date = date.fromisoformat((nr or "").split("T")[0])
                except ValueError:
                    continue
                item = {"topic_id": r["id"], "title": r["title"], "next_review": nr_date.isoformat()}
                if nr_date < today:
                    review_groups["overdue"].append(item)
                elif nr_date == today:
                    review_groups["today"].append(item)
                elif nr_date <= in_seven:
                    review_groups["this_week"].append(item)
            for k in review_groups:
                review_groups[k].sort(key=lambda x: x["next_review"])

            from . import practice as _practice
            practice_counts = _practice.counts_by_kind(subject_id)
            self._send_json({"ok": True, "modules": modules, "weakest": weakest,
                             "review_groups": review_groups, "practice_counts": practice_counts})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_review_api(self, qs: dict):
        """Topic recall queue (overdue/today/this-week) + due practice items."""
        try:
            from datetime import date, timedelta
            subject_id = self._resolve_subject_qs(qs)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return
            with connect() as conn:
                rows = conn.execute(
                    """
                    SELECT t.id AS topic_id, t.title, m.next_review, m.ease, m.interval_days
                    FROM mastery m JOIN topics t ON t.id = m.topic_id
                    WHERE t.subject_id = ? AND m.next_review IS NOT NULL AND t.learned = 0
                    """,
                    (subject_id,),
                ).fetchall()
            today = date.today()
            in_seven = today + timedelta(days=7)
            due = {"overdue": [], "today": [], "this_week": []}
            for r in rows:
                try:
                    nr = date.fromisoformat((r["next_review"] or "").split("T")[0])
                except ValueError:
                    continue
                item = {"topic_id": r["topic_id"], "title": r["title"], "next_review": nr.isoformat(),
                        "ease": r["ease"] or 2.5, "interval_days": r["interval_days"] or 0}
                if nr < today:
                    due["overdue"].append(item)
                elif nr == today:
                    due["today"].append(item)
                elif nr <= in_seven:
                    due["this_week"].append(item)
            for k in due:
                due[k].sort(key=lambda x: x["next_review"])
            from . import practice as _practice
            practice_due = _practice.due_items(subject_id, limit=40)
            for it in practice_due:
                it.pop("payload_json", None)
            self._send_json({"ok": True, "due": due, "practice_due": practice_due})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    # ---------- Derivation Trainer ----------

    def _handle_derive_page(self, qs: dict):
        try:
            from .derive_html import get_derive_html
            requested = qs.get("subject", [None])[0] or qs.get("subject_id", [None])[0]
            try:
                requested = int(requested) if requested else None
            except ValueError:
                requested = None
            subject_id = self._resolve_subject_id(requested)
            try:
                formula_id = int(qs.get("formula", [None])[0])
            except (TypeError, ValueError):
                self.send_error(400, "Missing formula id")
                return
            subjects = _get_subjects()
            subject = next((s for s in subjects if s["id"] == subject_id), (subjects[0] if subjects else {"name": "UniPhys"}))
            page = get_derive_html(subject["name"], subject_id or 0, formula_id)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_derive_start(self, qs: dict):
        """Ensure a derivation exists for the formula and return its public view (no answers)."""
        try:
            from . import derive
            formula_id = int(qs.get("formula", [None])[0])
            item = derive.get_or_generate(formula_id)
            self._send_json({"ok": True, **derive.public_view(item)})
        except (TypeError, ValueError):
            self._send_json({"ok": False, "error": "Missing or invalid formula id"})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_derive_grade_step(self):
        try:
            from . import derive, practice
            data = self._read_json()
            item = practice.get_item(int(data["item_id"]))
            if not item:
                self._send_json({"ok": False, "error": "Derivation not found"})
                return
            result = derive.grade_step(item, int(data["step_index"]), data.get("answer", ""))
            self._send_json({"ok": True, **result})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_derive_hint(self):
        try:
            from . import derive, practice
            data = self._read_json()
            item = practice.get_item(int(data["item_id"]))
            if not item:
                self._send_json({"ok": False, "error": "Derivation not found"})
                return
            self._send_json(derive.hint(item, int(data["step_index"]), int(data.get("level", 1))))
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_derive_finish(self):
        try:
            from . import derive
            data = self._read_json()
            result = derive.record_completion(
                int(data["item_id"]),
                correct=int(data.get("correct", 0)),
                total=int(data.get("total", 1)),
                hints_used=int(data.get("hints_used", 0)),
            )
            self._send_json({"ok": True, **result})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    # ---------- Misconception + sanity-check drills ----------

    def _handle_drill_page(self, qs: dict):
        try:
            from .drill_html import get_drill_html
            requested = qs.get("subject", [None])[0] or qs.get("subject_id", [None])[0]
            try:
                requested = int(requested) if requested else None
            except ValueError:
                requested = None
            subject_id = self._resolve_subject_id(requested)
            subjects = _get_subjects()
            subject = next((s for s in subjects if s["id"] == subject_id), (subjects[0] if subjects else {"name": "UniPhys"}))
            page = get_drill_html(subject["name"], subject_id or 0)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())
        except Exception as e:
            self.send_error(500, str(e))

    def _handle_drill_start(self, qs: dict):
        """Load an existing drill item, or generate a sanity-check for a formula."""
        try:
            from . import drills, practice
            item_param = qs.get("item", [None])[0]
            if item_param:
                item = practice.get_item(int(item_param))
                if not item:
                    self._send_json({"ok": False, "error": "Drill not found"})
                    return
            else:
                kind = qs.get("kind", [None])[0]
                formula = qs.get("formula", [None])[0]
                if kind == "sanity_check" and formula:
                    item = drills.generate_sanity_check(int(formula))
                else:
                    self._send_json({"ok": False, "error": "Missing item or kind+formula"})
                    return
            self._send_json({"ok": True, **drills.public_view(item)})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_drill_grade(self):
        try:
            from . import drills, practice
            data = self._read_json()
            item = practice.get_item(int(data["item_id"]))
            if not item:
                self._send_json({"ok": False, "error": "Drill not found"})
                return
            self._send_json(drills.grade_part(item, int(data["part_index"]), data.get("answer", "")))
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_drill_finish(self):
        try:
            from . import drills
            data = self._read_json()
            grades = [int(g) for g in (data.get("grades") or [])]
            res = drills.record_completion(int(data["item_id"]), grades=grades)
            self._send_json({"ok": True, **res})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_drill_harvest(self):
        """Scan the student's error history and (re)build misconception drill cards."""
        try:
            from . import drills
            data = self._read_json()
            requested = data.get("subject_id") or data.get("subject")
            try:
                requested = int(requested) if requested is not None else None
            except (TypeError, ValueError):
                requested = None
            subject_id = self._resolve_subject_id(requested)
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject"})
                return
            created = drills.harvest_misconceptions(subject_id)
            self._send_json({"ok": True, "created": created})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_lesson_get(self, topic_id: str):
        """Return the cached lesson for a topic (or {ok: true, lesson: null})."""
        try:
            tid = int(topic_id)
            from . import lesson_gen
            lesson = lesson_gen.get_lesson(tid)
            self._send_json({"ok": True, "lesson": lesson})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_lesson_generate(self, topic_id: str, *, force: bool):
        """Generate (or regenerate) a lesson via Claude CLI; blocking."""
        try:
            tid = int(topic_id)
            data = {}
            try:
                data = self._read_json() or {}
            except Exception:
                pass
            model = data.get("model") if isinstance(data, dict) else None
            grounded = bool(data.get("grounded")) if isinstance(data, dict) else False
            from . import lesson_gen
            lesson = lesson_gen.generate_lesson(tid, model=model, force=force, grounded=grounded)
            self._send_json({"ok": True, "lesson": lesson})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    # ---- Grounding: ground lessons in the user's own parsed textbook PDFs ----
    def _handle_grounding_status(self, topic_id: str):
        """Read-only: suggested page ranges, books needing a contents-index, parsed state."""
        try:
            from . import grounding, llamaparse
            grounding.register_library()  # idempotent; surfaces any root-only books
            st = grounding.topic_grounding_status(int(topic_id))
            self._send_json({"ok": True, "configured": llamaparse.is_configured(), **st})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_grounding_index(self, topic_id: str):
        """Build a book's chapter→page index once (parses ~18 front-matter pages)."""
        try:
            from . import grounding, llamaparse
            data = self._read_json() or {}
            pdf_id = int(data.get("pdf_id"))
            toc = grounding.build_toc(pdf_id)
            st = grounding.topic_grounding_status(int(topic_id))
            self._send_json({"ok": True, "configured": llamaparse.is_configured(),
                             "chapters": len(toc.get("chapters", [])), **st})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_grounding_parse(self, topic_id: str):
        """Parse a confirmed 0-indexed inclusive page range (agentic) and cache it."""
        try:
            from . import grounding, llamaparse
            data = self._read_json() or {}
            pdf_id = int(data.get("pdf_id"))
            start, end = int(data.get("start")), int(data.get("end"))
            if end < start:
                start, end = end, start
            # Guard rail against a surprise credit spend from a huge confirmed range.
            MAX_PAGES = 30
            pages = list(range(start, min(end, start + MAX_PAGES - 1) + 1))
            llamaparse.ensure_pages_parsed(pdf_id, pages)
            st = grounding.topic_grounding_status(int(topic_id))
            self._send_json({"ok": True, "configured": llamaparse.is_configured(),
                             "parsed_pages": len(pages), **st})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_topic_detail(self, topic_id: str):
        """Bundle right-rail data: parsed refs, prerequisites, recent attempts, notes, PDFs."""
        try:
            tid = int(topic_id)
            with connect() as conn:
                topic = conn.execute(
                    "SELECT id, code, title, parent_id, content, subject_id, depth FROM topics WHERE id = ?",
                    (tid,),
                ).fetchone()
                if not topic:
                    self._send_json({"ok": False, "error": "Topic not found"})
                    return
                parent = None
                if topic["parent_id"]:
                    p = conn.execute(
                        "SELECT id, code, title FROM topics WHERE id = ?", (topic["parent_id"],),
                    ).fetchone()
                    if p:
                        parent = {"id": p["id"], "code": p["code"], "title": p["title"]}
                siblings = []
                if topic["parent_id"]:
                    sib_rows = conn.execute(
                        "SELECT id, code, title FROM topics WHERE parent_id = ? AND id != ? ORDER BY id",
                        (topic["parent_id"], tid),
                    ).fetchall()
                    siblings = [{"id": r["id"], "code": r["code"], "title": r["title"]} for r in sib_rows]

                mastery_row = conn.execute(
                    "SELECT score, ease, interval_days, repetitions, last_reviewed, next_review "
                    "FROM mastery WHERE topic_id = ?",
                    (tid,),
                ).fetchone()
                mastery = dict(mastery_row) if mastery_row else None

                attempt_rows = conn.execute(
                    """
                    SELECT a.id, a.answered_at, a.marks_awarded, a.total_marks, a.sm2_grade,
                           q.text AS question_text
                    FROM attempts a
                    JOIN question_topics qt ON qt.question_id = a.question_id
                    JOIN questions q ON q.id = a.question_id
                    WHERE qt.topic_id = ?
                    ORDER BY a.answered_at DESC
                    LIMIT 5
                    """,
                    (tid,),
                ).fetchall()
                attempts = [
                    {
                        "id": r["id"],
                        "answered_at": r["answered_at"],
                        "marks_awarded": r["marks_awarded"],
                        "total_marks": r["total_marks"],
                        "sm2_grade": r["sm2_grade"],
                        "question_text": (r["question_text"] or "")[:200],
                    }
                    for r in attempt_rows
                ]

                note_rows = conn.execute(
                    """
                    SELECT sq.consolidation, sq.session_id, s.completed_at
                    FROM session_questions sq
                    JOIN sessions s ON s.id = sq.session_id
                    JOIN question_topics qt ON qt.question_id = sq.question_id
                    WHERE qt.topic_id = ? AND sq.consolidation IS NOT NULL AND sq.consolidation != ''
                    ORDER BY s.completed_at DESC
                    LIMIT 10
                    """,
                    (tid,),
                ).fetchall()
                notes = [
                    {"note": r["consolidation"], "session_id": r["session_id"], "at": r["completed_at"]}
                    for r in note_rows
                ]

                pdf_rows = conn.execute(
                    "SELECT id, filename, size, last_page FROM pdfs WHERE subject_id = ? ORDER BY uploaded_at DESC",
                    (topic["subject_id"],),
                ).fetchall()
                pdfs = [dict(r) for r in pdf_rows]

            refs = _parse_textbook_refs(topic["content"])
            references = {
                "hrk": refs.get("hrk"),
                "feynman": refs.get("feynman"),
                "feynman_url": _feynman_url(refs.get("feynman"), topic["title"]),
                "riley": refs.get("riley"),
                "sadri": refs.get("sadri"),
                "boas": refs.get("boas"),
                "other": refs.get("other"),
                "mode": refs.get("mode"),
            }

            self._send_json({
                "ok": True,
                "topic": {"id": topic["id"], "code": topic["code"], "title": topic["title"], "depth": topic["depth"]},
                "parent": parent,
                "siblings": siblings,
                "mastery": mastery,
                "attempts": attempts,
                "notes": notes,
                "pdfs": pdfs,
                "references": references,
            })
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_learn_pdf_meta(self, pdf_id: str):
        """Return PDF metadata including last_page so the client opens at the right spot."""
        try:
            pid = int(pdf_id)
            with connect() as conn:
                row = conn.execute(
                    "SELECT id, filename, size, last_page FROM pdfs WHERE id = ?",
                    (pid,),
                ).fetchone()
            if not row:
                self._send_json({"ok": False, "error": "PDF not found"})
                return
            self._send_json({
                "ok": True,
                "id": row["id"],
                "filename": row["filename"],
                "size": row["size"],
                "last_page": row["last_page"] or 1,
            })
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_learn_pdf_page(self, pdf_id: str):
        """Persist the last-viewed page for a PDF."""
        try:
            pid = int(pdf_id)
            data = self._read_json()
            page = int(data.get("page", 1))
            if page < 1:
                page = 1
            with connect() as conn:
                cur = conn.execute(
                    "UPDATE pdfs SET last_page = ? WHERE id = ?",
                    (page, pid),
                )
                conn.commit()
            if cur.rowcount == 0:
                self._send_json({"ok": False, "error": "PDF not found"})
                return
            self._send_json({"ok": True, "last_page": page})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_learn_pdf_serve(self, pdf_id: str):
        """Serve a PDF file."""
        try:
            pdf_id = int(pdf_id)
            
            with connect() as conn:
                pdf = conn.execute(
                    "SELECT filepath, filename FROM pdfs WHERE id = ?",
                    (pdf_id,)
                ).fetchone()
            
            if not pdf:
                self.send_error(404, "PDF not found")
                return
            
            filepath = Path(pdf["filepath"])
            if not filepath.exists():
                self.send_error(404, "PDF file not found")
                return
            
            with open(filepath, "rb") as f:
                content = f.read()
            
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Content-Disposition", f'inline; filename="{pdf["filename"]}"')
            self.end_headers()
            self.wfile.write(content)
        except (ConnectionResetError, BrokenPipeError):
            # Browser cancelled the request mid-stream (e.g. closed the PDF modal
            # before the file finished downloading). The connection is dead, so
            # don't try to send an error response — that would just raise again.
            return
        except Exception as e:
            try:
                self.send_error(500, str(e))
            except (ConnectionResetError, BrokenPipeError):
                return

    def _handle_learn_delete_pdf(self, pdf_id: str):
        """Delete a PDF file."""
        try:
            pdf_id = int(pdf_id)
            
            with connect() as conn:
                pdf = conn.execute(
                    "SELECT filepath FROM pdfs WHERE id = ?",
                    (pdf_id,)
                ).fetchone()
                
                if not pdf:
                    self._send_json({"ok": False, "error": "PDF not found"})
                    return
                
                # Delete file
                filepath = Path(pdf["filepath"])
                if filepath.exists():
                    filepath.unlink()
                
                # Delete from database
                conn.execute("DELETE FROM pdfs WHERE id = ?", (pdf_id,))
                conn.commit()
            
            self._send_json({"ok": True})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    # ---- Imported questions (user-supplied, token-free) ----------------------
    # The user formats questions in their own ChatGPT/Claude session (see the
    # Import tab's copy-prompt) and pastes the resulting JSON here. Nothing in
    # this group calls an LLM: storage is a plain INSERT, checking is SymPy.

    _IMAGE_TYPES = {
        ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".gif": "image/gif", ".webp": "image/webp", ".svg": "image/svg+xml",
    }

    def _handle_questions_import(self):
        """Insert one or more user-imported questions (source='imported').

        Mirrors the generated-question INSERT in daily.py, minus the LLM. Accepts
        either a single question object or an array under `questions`."""
        try:
            data = self._read_json() or {}
            subject_id = self._resolve_subject_id(data.get("subject_id"))
            if subject_id is None:
                self._send_json({"ok": False, "error": "No subject configured"})
                return
            items = data.get("questions")
            if isinstance(items, dict):
                items = [items]
            if not isinstance(items, list) or not items:
                self._send_json({"ok": False, "error": "No questions provided"})
                return
            ids = []
            with connect() as conn:
                for raw in items:
                    if not isinstance(raw, dict):
                        continue
                    text = (raw.get("text") or "").strip()
                    if not text:
                        continue
                    try:
                        marks = int(raw.get("marks") or 0)
                    except (TypeError, ValueError):
                        marks = 0
                    marks = max(0, marks)
                    markscheme = (raw.get("markscheme") or "").strip() or None
                    answer_expr = (raw.get("answer_expr") or "").strip() or None
                    scenario = (raw.get("topic") or "").strip() or None
                    cur = conn.execute(
                        "INSERT INTO questions(subject_id, source, text, marks, markscheme, "
                        "figure, scenario, mode, misconceptions, answer_expr) "
                        "VALUES(?, 'imported', ?, ?, ?, NULL, ?, NULL, NULL, ?) RETURNING id",
                        (subject_id, text, marks, markscheme, scenario, answer_expr),
                    )
                    ids.append(cur.fetchone()["id"])
                conn.commit()
            if not ids:
                self._send_json({"ok": False, "error": "No valid questions found (each needs text)"})
                return
            self._send_json({"ok": True, "ids": ids})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_imported_questions(self, qs: dict):
        """List the user's imported questions for the current subject."""
        try:
            subject_id = self._resolve_subject_id((qs.get("subject_id") or [None])[0])
            if subject_id is None:
                self._send_json({"ok": True, "questions": []})
                return
            with connect() as conn:
                rows = conn.execute(
                    "SELECT id, text, marks, markscheme, figure, scenario, answer_expr, created_at "
                    "FROM questions WHERE source='imported' AND subject_id=? ORDER BY id DESC",
                    (subject_id,),
                ).fetchall()
            out = []
            for r in rows:
                fig = json.loads(r["figure"]) if r["figure"] else None
                out.append({
                    "id": r["id"],
                    "text": r["text"],
                    "marks": r["marks"],
                    "markscheme": r["markscheme"] or "",
                    "topic": r["scenario"] or "",
                    "has_answer": bool(r["answer_expr"]),
                    "has_image": bool(isinstance(fig, dict) and fig.get("img")),
                    "figure": fig,
                    "created_at": r["created_at"],
                })
            self._send_json({"ok": True, "questions": out})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_question_check(self):
        """Token-free SymPy equivalence check of a typed final answer.

        Reuses symbolic.equivalent (the same checker grade.py feeds the LLM as a
        hint). Returns correct / incorrect / unknown (couldn't parse) — no LLM."""
        try:
            data = self._read_json() or {}
            qid = data.get("question_id")
            final_answer = (data.get("final_answer") or "").strip()
            with connect() as conn:
                row = conn.execute(
                    "SELECT answer_expr FROM questions WHERE id=? AND source='imported'",
                    (qid,),
                ).fetchone()
            if not row:
                self._send_json({"ok": False, "error": "Question not found"})
                return
            answer_expr = (row["answer_expr"] or "").strip()
            if not answer_expr:
                self._send_json({"ok": True, "result": "no_answer"})
                return
            if not final_answer:
                self._send_json({"ok": True, "result": "unknown", "answer_expr": answer_expr})
                return
            from . import symbolic
            verdict = symbolic.equivalent(final_answer, answer_expr)
            result = "correct" if verdict is True else "incorrect" if verdict is False else "unknown"
            self._send_json({"ok": True, "result": result, "answer_expr": answer_expr})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_question_image_upload(self, qid: str):
        """Attach an uploaded diagram image to an imported question. The file is
        stored on disk and the row's `figure` JSON is set to {"img": <serve-url>}."""
        try:
            try:
                qid = int(qid)
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "Bad question id"})
                return
            content_type = self.headers.get("Content-Type", "")
            if "multipart/form-data" not in content_type:
                self._send_json({"ok": False, "error": "Expected multipart/form-data"})
                return
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length > MAX_UPLOAD_BYTES:
                self._send_json({"ok": False, "error": f"Upload too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)"})
                return
            with connect() as conn:
                row = conn.execute(
                    "SELECT id FROM questions WHERE id=? AND source='imported'", (qid,),
                ).fetchone()
            if not row:
                self._send_json({"ok": False, "error": "Question not found"})
                return

            body = self.rfile.read(content_length)
            boundary = None
            for part in content_type.split(";"):
                part = part.strip()
                if part.startswith("boundary="):
                    boundary = part[9:].strip('"')
                    break
            if not boundary:
                self._send_json({"ok": False, "error": "No boundary in content-type"})
                return

            # Parse multipart manually (cgi removed in 3.13), mirroring upload-pdf.
            saved_path = None
            for part in body.split(f"--{boundary}".encode())[1:]:
                if part.strip() == b"--" or not part.strip():
                    continue
                if b"\r\n\r\n" not in part:
                    continue
                headers_bytes, content = part.split(b"\r\n\r\n", 1)
                headers_str = headers_bytes.decode("utf-8", errors="ignore")
                field_name = filename = None
                for line in headers_str.split("\r\n"):
                    if line.lower().startswith("content-disposition:"):
                        for param in line.split(";"):
                            param = param.strip()
                            if param.startswith("name="):
                                field_name = param[5:].strip('"')
                            elif param.startswith("filename="):
                                filename = param[9:].strip('"')
                if content.endswith(b"\r\n"):
                    content = content[:-2]
                if field_name == "file" and filename:
                    ext = Path(filename).suffix.lower()
                    if ext not in self._IMAGE_TYPES:
                        self._send_json({"ok": False, "error": "Unsupported image type"})
                        return
                    img_dir = config.DATA_DIR / "question_images"
                    img_dir.mkdir(parents=True, exist_ok=True)
                    saved_path = img_dir / f"{qid}{ext}"
                    # Drop any prior image (possibly a different extension).
                    for old in img_dir.glob(f"{qid}.*"):
                        if old != saved_path:
                            old.unlink(missing_ok=True)
                    with open(saved_path, "wb") as f:
                        f.write(content)
                    break
            if not saved_path:
                self._send_json({"ok": False, "error": "No image file in upload"})
                return
            url = f"/api/questions/image/{qid}"
            with connect() as conn:
                conn.execute("UPDATE questions SET figure=? WHERE id=?",
                             (json.dumps({"img": url}), qid))
                conn.commit()
            self._send_json({"ok": True, "img": url})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def _handle_question_image_serve(self, qid: str):
        """Serve a stored diagram image (looked up by question id)."""
        try:
            qid = int(qid)
            img_dir = config.DATA_DIR / "question_images"
            match = next(iter(sorted(img_dir.glob(f"{qid}.*"))), None) if img_dir.exists() else None
            if not match or not match.exists():
                self.send_error(404, "Image not found")
                return
            ctype = self._IMAGE_TYPES.get(match.suffix.lower(), "application/octet-stream")
            content = match.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)
        except (ConnectionResetError, BrokenPipeError):
            return
        except Exception as e:
            try:
                self.send_error(500, str(e))
            except (ConnectionResetError, BrokenPipeError):
                return

    def _handle_delete_question(self, qid: str):
        """Delete a user-imported question and its diagram image. Guarded to
        source='imported' so generated / past-paper rows can't be removed here."""
        try:
            try:
                qid = int(qid)
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "Bad question id"})
                return
            with connect() as conn:
                row = conn.execute(
                    "SELECT id FROM questions WHERE id=? AND source='imported'", (qid,),
                ).fetchone()
                if not row:
                    self._send_json({"ok": False, "error": "Question not found"})
                    return
                conn.execute("DELETE FROM question_topics WHERE question_id=?", (qid,))
                conn.execute("DELETE FROM questions WHERE id=?", (qid,))
                conn.commit()
            img_dir = config.DATA_DIR / "question_images"
            if img_dir.exists():
                for p in img_dir.glob(f"{qid}.*"):
                    p.unlink(missing_ok=True)
            self._send_json({"ok": True})
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)})

    def log_message(self, format, *args):
        pass


def start_server(port: int = PORT):
    # init_db is idempotent (CREATE TABLE IF NOT EXISTS) and runs migrate() at the end,
    # so new tables/columns land for existing databases on dashboard launch.
    init_db()
    bundle = config.ROOT / "static" / "app.js"
    if not bundle.exists():
        print("\n⚠  Front-end bundle missing (static/app.js).")
        print("   Build it once with:  npm install && npm run build\n")
    server = ThreadingHTTPServer(("127.0.0.1", port), DashboardHandler)
    server.daemon_threads = True
    print(f"UniPhys Dashboard running at http://localhost:{port}")
    print(f"Database: {config.DB_PATH}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
        server.server_close()


if __name__ == "__main__":
    start_server()
