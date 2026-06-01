import sqlite3
from contextlib import contextmanager
from .config import DB_PATH, DATA_DIR

SCHEMA = """
CREATE TABLE IF NOT EXISTS subjects (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    board TEXT NOT NULL,
    spec_pdf TEXT,
    spec_file_id TEXT
);

-- OFF-LIMITS: do NOT ingest entries from the spec's "Mathematical Notation"
-- appendix (Appendix 2 / section titled "Notation") into this table.
-- Those appendix entries share the same N.M numbering as real topic codes
-- and caused 110 symbol definitions (Σ, nCr, ℕ, dy/dx, …) to appear as
-- selectable topics. Only ingest content from the numbered topic sections.
CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY,
    subject_id INTEGER NOT NULL REFERENCES subjects(id),
    code TEXT NOT NULL,
    title TEXT NOT NULL,
    parent_id INTEGER REFERENCES topics(id),
    depth INTEGER NOT NULL,
    content TEXT,
    learned INTEGER NOT NULL DEFAULT 0,
    UNIQUE(subject_id, code)
);
CREATE INDEX IF NOT EXISTS idx_topics_subject ON topics(subject_id);
CREATE INDEX IF NOT EXISTS idx_topics_parent ON topics(parent_id);

CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY,
    subject_id INTEGER NOT NULL REFERENCES subjects(id),
    label TEXT NOT NULL,
    qp_path TEXT NOT NULL,
    ms_path TEXT,
    qp_file_id TEXT,
    ms_file_id TEXT,
    extracted_at TEXT,
    UNIQUE(subject_id, label)
);

CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY,
    paper_id INTEGER REFERENCES papers(id),
    subject_id INTEGER NOT NULL REFERENCES subjects(id),
    source TEXT NOT NULL,           -- 'past_paper' or 'generated'
    qnum TEXT,                       -- e.g. '3(b)(ii)'
    text TEXT NOT NULL,
    marks INTEGER NOT NULL,
    markscheme TEXT,
    figure TEXT,                     -- optional Chart.js JSON for generated questions
    scenario TEXT,                   -- short kebab-case tag describing the physical scenario (generated questions)
    mode TEXT,                       -- 'computational', 'conceptual', or 'code' (generated questions)
    misconceptions TEXT,             -- JSON array of common misconception bullets (generated questions)
    answer_expr TEXT,                -- canonical final answer (symbolic/numeric) for SymPy checking
    flagged INTEGER NOT NULL DEFAULT 0,
    flag_reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_questions_subject ON questions(subject_id);
CREATE INDEX IF NOT EXISTS idx_questions_paper ON questions(paper_id);

CREATE TABLE IF NOT EXISTS question_topics (
    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    PRIMARY KEY (question_id, topic_id)
);
CREATE INDEX IF NOT EXISTS idx_qt_topic ON question_topics(topic_id);

CREATE TABLE IF NOT EXISTS mastery (
    topic_id INTEGER PRIMARY KEY REFERENCES topics(id) ON DELETE CASCADE,
    score REAL NOT NULL DEFAULT 0.0,        -- 0..1
    ease REAL NOT NULL DEFAULT 2.5,         -- SM-2 ease factor
    interval_days INTEGER NOT NULL DEFAULT 0,
    repetitions INTEGER NOT NULL DEFAULT 0,
    last_reviewed TEXT,
    next_review TEXT
);

CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY,
    question_id INTEGER NOT NULL REFERENCES questions(id),
    answered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    user_answer TEXT NOT NULL,
    marks_awarded INTEGER NOT NULL,
    total_marks INTEGER NOT NULL,
    sm2_grade INTEGER NOT NULL,             -- 0..5
    feedback TEXT,
    time_spent_seconds INTEGER,             -- wall-clock from question shown to submit
    error_tags TEXT                         -- comma-separated tags from grading
);
CREATE INDEX IF NOT EXISTS idx_attempts_question ON attempts(question_id);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    subject_id INTEGER NOT NULL REFERENCES subjects(id),
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT,
    mode TEXT NOT NULL DEFAULT 'daily',     -- 'daily' or 'mock_paper'
    paper_id INTEGER REFERENCES papers(id)  -- only set for mock_paper sessions
);

CREATE TABLE IF NOT EXISTS session_questions (
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES questions(id),
    kind TEXT NOT NULL,                     -- 'new' or 'recall'
    position INTEGER NOT NULL,
    attempt_id INTEGER REFERENCES attempts(id),
    consolidation TEXT,
    PRIMARY KEY (session_id, position)
);

CREATE TABLE IF NOT EXISTS files_cache (
    path TEXT PRIMARY KEY,
    file_id TEXT NOT NULL,
    uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pdfs (
    id INTEGER PRIMARY KEY,
    subject_id INTEGER NOT NULL REFERENCES subjects(id),
    filename TEXT NOT NULL,
    filepath TEXT NOT NULL,
    size INTEGER,
    uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_page INTEGER NOT NULL DEFAULT 1,
    -- 'upload' (Learn-rail) or 'library' (registered root textbook used for grounding)
    kind TEXT NOT NULL DEFAULT 'upload'
);

-- LlamaParse output cached per PDF page (page_no is 0-indexed PDF page, as
-- LlamaParse target_pages expects). Parse-once-cache-forever, like lessons.
CREATE TABLE IF NOT EXISTS pdf_pages (
    pdf_id INTEGER NOT NULL REFERENCES pdfs(id) ON DELETE CASCADE,
    page_no INTEGER NOT NULL,
    md TEXT,
    parsed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (pdf_id, page_no)
);

-- Per-book table-of-contents map: {chapter_label: printed_start_page} plus the
-- printed→PDF page offset, so chapter refs resolve to suggested PDF page ranges.
CREATE TABLE IF NOT EXISTS pdf_toc (
    pdf_id INTEGER PRIMARY KEY REFERENCES pdfs(id) ON DELETE CASCADE,
    toc_json TEXT,
    page_offset INTEGER NOT NULL DEFAULT 0,
    built_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS lessons (
    topic_id INTEGER PRIMARY KEY REFERENCES topics(id) ON DELETE CASCADE,
    concept_md TEXT,
    equations_json TEXT,
    worked_examples_md TEXT,
    pitfalls_md TEXT,
    intuition_md TEXT,
    generated_at TEXT,
    model TEXT,
    -- JSON list of grounding citations: [{"file","pdf_id","pages":[a,b],"label"}]
    sources_json TEXT
);

CREATE TABLE IF NOT EXISTS formulas (
    id INTEGER PRIMARY KEY,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    latex TEXT NOT NULL,
    vars_json TEXT,
    UNIQUE(topic_id, name)
);
CREATE INDEX IF NOT EXISTS idx_formulas_topic ON formulas(topic_id);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Focus-time log for the Work-tab study timer: one row per local calendar day,
-- seconds accumulated. Written by the SPA's global timer (POST /api/worklog).
CREATE TABLE IF NOT EXISTS study_time (
    day TEXT PRIMARY KEY,                   -- 'YYYY-MM-DD' (local)
    seconds INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Active-practice items: derivation walkthroughs, misconception cards, sanity checks.
-- One row = one practiseable artefact, generated-and-cached like lessons.
CREATE TABLE IF NOT EXISTS practice_items (
    id INTEGER PRIMARY KEY,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    formula_id INTEGER REFERENCES formulas(id) ON DELETE CASCADE,  -- null for misconception cards
    kind TEXT NOT NULL,             -- 'derivation' | 'misconception' | 'sanity_check'
    prompt_md TEXT,                 -- what the student sees first
    payload_json TEXT,              -- kind-specific: derivation steps / correction / expected reasoning
    source_question_id INTEGER REFERENCES questions(id),  -- for misconception cards
    generated_at TEXT,
    model TEXT
);
CREATE INDEX IF NOT EXISTS idx_practice_topic ON practice_items(topic_id);
CREATE INDEX IF NOT EXISTS idx_practice_kind ON practice_items(kind);
-- Dedup key: one item per (kind, formula, source question). COALESCE so NULL
-- formula_id / source_question_id collapse to a sentinel (SQLite treats raw NULLs
-- as distinct, which would otherwise defeat the uniqueness).
CREATE UNIQUE INDEX IF NOT EXISTS idx_practice_item_key
    ON practice_items(kind, COALESCE(formula_id, -1), COALESCE(source_question_id, -1));

CREATE TABLE IF NOT EXISTS practice_attempts (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES practice_items(id) ON DELETE CASCADE,
    answered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    user_answer TEXT,
    score REAL,                     -- 0..1 (fraction of steps correct / reasoning quality)
    sm2_grade INTEGER NOT NULL,     -- 0..5
    hints_used INTEGER NOT NULL DEFAULT 0,
    feedback TEXT
);
CREATE INDEX IF NOT EXISTS idx_practice_attempts_item ON practice_attempts(item_id);

-- SM-2 schedule per practice item (mirrors `mastery`, but practice-item-keyed
-- so derivation/drill recall is tracked independently of question-driven mastery).
CREATE TABLE IF NOT EXISTS practice_schedule (
    item_id INTEGER PRIMARY KEY REFERENCES practice_items(id) ON DELETE CASCADE,
    score REAL NOT NULL DEFAULT 0.0,        -- 0..1 EMA of grade/5
    ease REAL NOT NULL DEFAULT 2.5,
    interval_days INTEGER NOT NULL DEFAULT 0,
    repetitions INTEGER NOT NULL DEFAULT 0,
    last_reviewed TEXT,
    next_review TEXT
);
CREATE INDEX IF NOT EXISTS idx_practice_schedule_due ON practice_schedule(next_review);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(exist_ok=True)
    # timeout: block (don't raise) while another thread holds a write lock.
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # WAL lets readers and a writer coexist — the dashboard is a ThreadingHTTPServer,
    # so concurrent requests share this DB. busy_timeout backs up the connect timeout.
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
    migrate()


def migrate() -> None:
    with connect() as conn:
        topic_cols = {c["name"] for c in conn.execute("PRAGMA table_info(topics)").fetchall()}
        if "learned" not in topic_cols:
            conn.execute("ALTER TABLE topics ADD COLUMN learned INTEGER NOT NULL DEFAULT 0")

        pdf_cols = {c["name"] for c in conn.execute("PRAGMA table_info(pdfs)").fetchall()}
        if pdf_cols and "last_page" not in pdf_cols:
            conn.execute("ALTER TABLE pdfs ADD COLUMN last_page INTEGER NOT NULL DEFAULT 1")
        if pdf_cols and "kind" not in pdf_cols:
            conn.execute("ALTER TABLE pdfs ADD COLUMN kind TEXT NOT NULL DEFAULT 'upload'")

        lesson_cols = {c["name"] for c in conn.execute("PRAGMA table_info(lessons)").fetchall()}
        if lesson_cols and "sources_json" not in lesson_cols:
            # Grounding citations written by lesson_gen when a lesson is grounded in PDFs.
            conn.execute("ALTER TABLE lessons ADD COLUMN sources_json TEXT")

        # pdf_pages / pdf_toc are created by SCHEMA's CREATE TABLE IF NOT EXISTS.

        question_cols = {c["name"] for c in conn.execute("PRAGMA table_info(questions)").fetchall()}
        if question_cols and "answer_expr" not in question_cols:
            # Canonical final answer (symbolic/numeric) for deterministic SymPy checking.
            conn.execute("ALTER TABLE questions ADD COLUMN answer_expr TEXT")

        attempt_cols = {c["name"] for c in conn.execute("PRAGMA table_info(attempts)").fetchall()}
        if attempt_cols and "error_tags" not in attempt_cols:
            # record_attempt writes error_tags; older schemas created the table without it.
            conn.execute("ALTER TABLE attempts ADD COLUMN error_tags TEXT")

        conn.commit()


@contextmanager
def tx():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_subject(conn: sqlite3.Connection, name: str):
    return conn.execute("SELECT * FROM subjects WHERE name = ?", (name,)).fetchone()


def upsert_subject(conn: sqlite3.Connection, name: str, board: str, spec_pdf: str | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO subjects(name, board, spec_pdf) VALUES(?,?,?) "
        "ON CONFLICT(name) DO UPDATE SET board=excluded.board, spec_pdf=excluded.spec_pdf "
        "RETURNING id",
        (name, board, spec_pdf),
    )
    return cur.fetchone()["id"]
