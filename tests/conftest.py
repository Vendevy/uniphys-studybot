"""Shared pytest fixtures.

`tmp_db` redirects the SQLite database to a throwaway temp file (and runs the
schema + migrations) so tests never touch the real studybot.db. `connect()`
reads `db.DB_PATH`/`db.DATA_DIR` live, so monkeypatching those is sufficient for
every module that imports `from .db import connect`.
"""
import shutil
import tempfile
from pathlib import Path

import pytest

import studybot.db as db


@pytest.fixture
def tmp_db(monkeypatch):
    d = Path(tempfile.mkdtemp())
    monkeypatch.setattr(db, "DB_PATH", d / "test.db")
    monkeypatch.setattr(db, "DATA_DIR", d)
    db.init_db()
    yield db
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def seeded(tmp_db):
    """A subject + topic + formula; returns their ids."""
    with tmp_db.connect() as c:
        sid = c.execute("INSERT INTO subjects(name, board) VALUES('UniPhys','UoL') RETURNING id").fetchone()["id"]
        tid = c.execute(
            "INSERT INTO topics(subject_id, code, title, depth) VALUES(?,?,?,?) RETURNING id",
            (sid, "1.1", "Kinematics", 1),
        ).fetchone()["id"]
        fid = c.execute(
            "INSERT INTO formulas(topic_id, name, latex) VALUES(?,?,?) RETURNING id",
            (tid, "SUVAT velocity", "v = u + a t"),
        ).fetchone()["id"]
        c.commit()
    return {"subject_id": sid, "topic_id": tid, "formula_id": fid}
