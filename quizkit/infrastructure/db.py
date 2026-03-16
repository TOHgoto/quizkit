from __future__ import annotations

import sqlite3
from pathlib import Path


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS lecture_sources (
    source_path TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL,
    indexed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_key TEXT NOT NULL,
    version INTEGER NOT NULL,
    source_path TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    question_no INTEGER,
    lecture TEXT,
    question_type TEXT NOT NULL,
    question_text TEXT NOT NULL,
    options_json TEXT,
    answer_text TEXT NOT NULL,
    explanation TEXT,
    tags_json TEXT,
    difficulty TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE(canonical_key, version)
);

CREATE INDEX IF NOT EXISTS idx_questions_active_lecture
ON questions (is_active, lecture);

CREATE TABLE IF NOT EXISTS exams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    lecture_filter_json TEXT NOT NULL,
    question_count_requested INTEGER NOT NULL,
    question_count_generated INTEGER NOT NULL,
    exam_duration_seconds INTEGER NOT NULL DEFAULT 2400
);

CREATE TABLE IF NOT EXISTS exam_questions (
    exam_id INTEGER NOT NULL,
    question_order INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    source_hash TEXT NOT NULL,
    PRIMARY KEY (exam_id, question_order),
    FOREIGN KEY (exam_id) REFERENCES exams(id),
    FOREIGN KEY (question_id) REFERENCES questions(id)
);

CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id INTEGER NOT NULL,
    submitted_at TEXT NOT NULL,
    score INTEGER NOT NULL,
    total INTEGER NOT NULL,
    FOREIGN KEY (exam_id) REFERENCES exams(id)
);

CREATE TABLE IF NOT EXISTS attempt_answers (
    attempt_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    selected_option TEXT,
    is_correct INTEGER NOT NULL,
    question_snapshot_json TEXT NOT NULL,
    PRIMARY KEY (attempt_id, question_id),
    FOREIGN KEY (attempt_id) REFERENCES attempts(id),
    FOREIGN KEY (question_id) REFERENCES questions(id)
);

CREATE TABLE IF NOT EXISTS llm_cache (
    request_hash TEXT PRIMARY KEY,
    task_type TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    response_text TEXT NOT NULL,
    response_json TEXT,
    usage_json TEXT,
    created_at TEXT NOT NULL,
    last_accessed_at TEXT NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS llm_audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_type TEXT NOT NULL,
    request_hash TEXT,
    provider TEXT,
    model TEXT,
    question_id INTEGER,
    attempt_id INTEGER,
    status TEXT NOT NULL,
    cache_hit INTEGER NOT NULL DEFAULT 0,
    retries INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    total_tokens INTEGER,
    error_message TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (question_id) REFERENCES questions(id),
    FOREIGN KEY (attempt_id) REFERENCES attempts(id)
);

CREATE INDEX IF NOT EXISTS idx_llm_audit_task_created
ON llm_audit_logs (task_type, created_at);

CREATE TABLE IF NOT EXISTS question_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id INTEGER NOT NULL,
    request_hash TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    draft_question_text TEXT,
    draft_options_json TEXT,
    draft_answer_text TEXT,
    draft_rationale TEXT,
    draft_content_markdown TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    applied_at TEXT,
    UNIQUE(question_id, request_hash),
    FOREIGN KEY (question_id) REFERENCES questions(id)
);

CREATE INDEX IF NOT EXISTS idx_question_drafts_status_created
ON question_drafts (status, created_at);
"""



def get_connection(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn



def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    run_migrations(conn)
    conn.commit()


def run_migrations(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            id TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
        """
    )

    cols = conn.execute("PRAGMA table_info(exams)").fetchall()
    col_names = {row[1] for row in cols}
    if "exam_duration_seconds" not in col_names:
        conn.execute(
            "ALTER TABLE exams ADD COLUMN exam_duration_seconds INTEGER NOT NULL DEFAULT 2400"
        )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS llm_cache (
            request_hash TEXT PRIMARY KEY,
            task_type TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            response_text TEXT NOT NULL,
            response_json TEXT,
            usage_json TEXT,
            created_at TEXT NOT NULL,
            last_accessed_at TEXT NOT NULL,
            hit_count INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS llm_audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_type TEXT NOT NULL,
            request_hash TEXT,
            provider TEXT,
            model TEXT,
            question_id INTEGER,
            attempt_id INTEGER,
            status TEXT NOT NULL,
            cache_hit INTEGER NOT NULL DEFAULT 0,
            retries INTEGER NOT NULL DEFAULT 0,
            latency_ms INTEGER,
            prompt_tokens INTEGER,
            completion_tokens INTEGER,
            total_tokens INTEGER,
            error_message TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (question_id) REFERENCES questions(id),
            FOREIGN KEY (attempt_id) REFERENCES attempts(id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_llm_audit_task_created ON llm_audit_logs (task_type, created_at)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS question_drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER NOT NULL,
            request_hash TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            draft_question_text TEXT,
            draft_options_json TEXT,
            draft_answer_text TEXT,
            draft_rationale TEXT,
            draft_content_markdown TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            applied_at TEXT,
            UNIQUE(question_id, request_hash),
            FOREIGN KEY (question_id) REFERENCES questions(id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_question_drafts_status_created ON question_drafts (status, created_at)"
    )
