"""Schema creation + migration are complete and idempotent."""
import sqlite3

import studybot.db as db


def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _cols(conn, table):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def test_new_tables_present(tmp_db):
    with tmp_db.connect() as c:
        tables = _tables(c)
    for t in ("practice_items", "practice_attempts", "practice_schedule"):
        assert t in tables


def test_required_columns_present(tmp_db):
    with tmp_db.connect() as c:
        assert "answer_expr" in _cols(c, "questions")
        assert "error_tags" in _cols(c, "attempts")  # was missing from SCHEMA historically


def test_init_db_is_idempotent(tmp_db):
    # Running the whole init again must not raise (all CREATE ... IF NOT EXISTS / additive).
    tmp_db.init_db()
    tmp_db.init_db()
    with tmp_db.connect() as c:
        assert "practice_items" in _tables(c)


def test_migrate_adds_missing_columns(tmp_db, monkeypatch):
    # Simulate a legacy DB lacking the new columns, then ensure migrate() backfills them.
    with tmp_db.connect() as c:
        c.execute("DROP TABLE questions")
        c.execute("CREATE TABLE questions (id INTEGER PRIMARY KEY, text TEXT, marks INTEGER, markscheme TEXT)")
        c.execute("DROP TABLE attempts")
        c.execute("CREATE TABLE attempts (id INTEGER PRIMARY KEY, question_id INTEGER, user_answer TEXT, "
                  "marks_awarded INTEGER, total_marks INTEGER, sm2_grade INTEGER)")
        c.commit()
    tmp_db.migrate()
    with tmp_db.connect() as c:
        assert "answer_expr" in _cols(c, "questions")
        assert "error_tags" in _cols(c, "attempts")


def test_practice_dedup_index_enforced(tmp_db, seeded=None):
    # The COALESCE unique index must reject a duplicate (kind, formula, source) row.
    with tmp_db.connect() as c:
        sid = c.execute("INSERT INTO subjects(name,board) VALUES('S','B') RETURNING id").fetchone()["id"]
        tid = c.execute("INSERT INTO topics(subject_id,code,title,depth) VALUES(?,?,?,1) RETURNING id",
                        (sid, "1", "T")).fetchone()["id"]
        c.execute("INSERT INTO practice_items(topic_id,kind) VALUES(?, 'misconception')", (tid,))
        c.commit()
        try:
            c.execute("INSERT INTO practice_items(topic_id,kind) VALUES(?, 'misconception')", (tid,))
            c.commit()
            raised = False
        except sqlite3.IntegrityError:
            raised = True
    assert raised, "duplicate (kind, NULL formula, NULL source) should violate the unique index"
