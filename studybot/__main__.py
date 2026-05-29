"""CLI entry point. Run with: python -m studybot <command>"""
from __future__ import annotations

import argparse
import sys

from . import config
from .db import connect, init_db
from .load_tree import load_tree
from .daily import build_session
from .grade import grade_answer, record_attempt
from .progress import render, subject_progress
from .dashboard import start_server, PORT as DEFAULT_PORT


SUBJECTS = {
    "uniphys": {
        "name": "University Physics (Liverpool Y1)",
        "board": "University of Liverpool",
        "spec": None,
        "papers_dir": None,
        "ms_dir": None,
    },
}


def cmd_init(args):
    init_db()
    print(f"Initialized db at {config.DB_PATH}")


def cmd_load_tree(args):
    s = SUBJECTS[args.subject]
    load_tree(s["name"], s["board"], config.UNIPHYS_TREE)


def cmd_extract_spec(args):
    print("Use `python -m studybot load-tree uniphys` instead (no spec PDF).")
    sys.exit(1)


def cmd_build_questions(args):
    print("No past papers for uniphys — questions are generated from the topic tree.")
    sys.exit(1)


def cmd_study(args):
    s = SUBJECTS[args.subject]
    with connect() as conn:
        subj = conn.execute("SELECT id FROM subjects WHERE name = ?", (s["name"],)).fetchone()
    if subj is None:
        print(f"No subject loaded. Run `extract-spec {args.subject}` first.")
        sys.exit(1)

    session_id = build_session(subj["id"])

    with connect() as conn:
        items = conn.execute(
            """
            SELECT sq.position, sq.kind, q.id AS qid, q.text, q.marks, q.qnum
            FROM session_questions sq JOIN questions q ON q.id = sq.question_id
            WHERE sq.session_id = ? ORDER BY sq.position
            """,
            (session_id,),
        ).fetchall()

    print(f"\n=== Daily session #{session_id} — {len(items)} questions ===\n")
    for it in items:
        print("=" * 70)
        print(f"[{it['position']+1}/{len(items)}] {it['kind'].upper()}  ({it['marks']} marks)")
        if it["qnum"]:
            print(f"Past paper Q{it['qnum']}")
        print()
        print(it["text"])
        print()
        print("Type your answer. End with a blank line:")
        lines: list[str] = []
        while True:
            try:
                line = input()
            except EOFError:
                break
            if line == "":
                if lines and lines[-1] == "":
                    lines.pop()
                    break
                if not lines:
                    break
            lines.append(line)
        answer = "\n".join(lines).strip()
        if not answer:
            print("(skipped — 0 marks)\n")
            record_attempt(
                question_id=it["qid"],
                session_id=session_id,
                position=it["position"],
                user_answer="[skipped]",
                grade_result={
                    "marks_awarded": 0,
                    "total_marks": it["marks"],
                    "sm2_grade": 0,
                    "feedback": "Skipped without answering.",
                    "error_tags": [],
                },
            )
            continue

        print("\nGrading...")
        result = grade_answer(it["qid"], answer)
        record_attempt(
            question_id=it["qid"],
            session_id=session_id,
            position=it["position"],
            user_answer=answer,
            grade_result=result,
        )
        print(f"\n--> {result['marks_awarded']}/{result['total_marks']}  "
              f"(SM-2 grade: {result['sm2_grade']}/5)\n")
        print(result["feedback"])
        print()

    with connect() as conn:
        conn.execute(
            "UPDATE sessions SET completed_at = CURRENT_TIMESTAMP WHERE id = ?",
            (session_id,),
        )
        conn.commit()
    print("\nSession complete. Run `python -m studybot progress` to see updated mastery.")


def cmd_progress(args):
    s = SUBJECTS[args.subject]
    with connect() as conn:
        subj = conn.execute("SELECT id, name FROM subjects WHERE name = ?", (s["name"],)).fetchone()
    if subj is None:
        print(f"No subject loaded.")
        return
    p = subject_progress(subj["id"])
    print(render(subj["name"], p))


def cmd_dashboard(args):
    start_server(port=args.port)


def main():
    parser = argparse.ArgumentParser(prog="studybot")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="Create the database").set_defaults(func=cmd_init)

    p = sub.add_parser("load-tree", help="Load topic tree from JSON (for uniphys)")
    p.add_argument("subject", choices=SUBJECTS.keys())
    p.set_defaults(func=cmd_load_tree)

    p = sub.add_parser("extract-spec", help="Extract topic tree from spec PDF")
    p.add_argument("subject", choices=SUBJECTS.keys())
    p.set_defaults(func=cmd_extract_spec)

    p = sub.add_parser("build-questions", help="Extract & tag questions from past papers")
    p.add_argument("subject", choices=SUBJECTS.keys())
    p.set_defaults(func=cmd_build_questions)

    p = sub.add_parser("study", help="Run today's session (7 new + 3 recall)")
    p.add_argument("subject", choices=SUBJECTS.keys())
    p.set_defaults(func=cmd_study)

    p = sub.add_parser("progress", help="Show mastery dashboard")
    p.add_argument("subject", choices=SUBJECTS.keys())
    p.set_defaults(func=cmd_progress)

    p = sub.add_parser("dashboard", help="Launch local web dashboard")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port to run on (default: {DEFAULT_PORT})")
    p.set_defaults(func=cmd_dashboard)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
