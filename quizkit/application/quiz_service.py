from __future__ import annotations

import json
import random
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any

from quizkit.domain.parser import ParsedQuestion, file_hash, parse_markdown_file


def utc_now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def reindex_lectures(conn: sqlite3.Connection, lecture_dir: Path) -> dict[str, int]:
    files = sorted(p for p in lecture_dir.glob("**/*.md") if p.is_file())

    stats = {
        "files_scanned": len(files),
        "files_reparsed": 0,
        "questions_upserted": 0,
    }

    for md_path in files:
        content = md_path.read_text(encoding="utf-8")
        source_hash = file_hash(content)
        source_path = str(md_path.resolve())

        existing = conn.execute(
            "SELECT content_hash FROM lecture_sources WHERE source_path = ?",
            (source_path,),
        ).fetchone()

        conn.execute(
            """
            INSERT INTO lecture_sources (source_path, content_hash, indexed_at)
            VALUES (?, ?, ?)
            ON CONFLICT(source_path) DO UPDATE SET
                content_hash = excluded.content_hash,
                indexed_at = excluded.indexed_at
            """,
            (source_path, source_hash, utc_now()),
        )

        if existing and existing["content_hash"] == source_hash:
            continue

        stats["files_reparsed"] += 1

        questions = parse_markdown_file(md_path.resolve(), content)
        for q in questions:
            inserted = _upsert_question(conn, q)
            if inserted:
                stats["questions_upserted"] += 1

    conn.commit()
    return stats


def _upsert_question(conn: sqlite3.Connection, question: ParsedQuestion) -> bool:
    row = conn.execute(
        """
        SELECT id, source_hash, version
        FROM questions
        WHERE canonical_key = ?
        ORDER BY version DESC
        LIMIT 1
        """,
        (question.canonical_key,),
    ).fetchone()

    if row and row["source_hash"] == question.source_hash:
        conn.execute(
            "UPDATE questions SET is_active = 1 WHERE id = ?",
            (row["id"],),
        )
        return False

    version = 1 if not row else int(row["version"]) + 1
    conn.execute(
        """
        INSERT INTO questions (
            canonical_key,
            version,
            source_path,
            source_hash,
            question_no,
            lecture,
            question_type,
            question_text,
            options_json,
            answer_text,
            explanation,
            tags_json,
            difficulty,
            is_active,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
        """,
        (
            question.canonical_key,
            version,
            question.source_path,
            question.source_hash,
            question.question_no,
            question.lecture,
            question.question_type,
            question.question_text,
            json.dumps(question.options, ensure_ascii=False),
            question.answer_text,
            question.explanation,
            json.dumps(question.tags, ensure_ascii=False),
            question.difficulty,
            utc_now(),
        ),
    )
    conn.execute(
        """
        UPDATE questions
        SET is_active = 0
        WHERE canonical_key = ?
          AND version < ?
        """,
        (question.canonical_key, version),
    )
    return True


def get_available_lectures(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        """
        SELECT DISTINCT lecture
        FROM questions
        WHERE is_active = 1 AND lecture IS NOT NULL AND lecture != ''
        ORDER BY lecture
        """
    ).fetchall()
    return [row["lecture"] for row in rows]


def count_eligible_questions(conn: sqlite3.Connection, lectures: list[str]) -> int:
    sql = """
    SELECT COUNT(*) AS cnt
    FROM questions
    WHERE is_active = 1
      AND question_type IN ('single_choice', 'true_false')
      AND options_json IS NOT NULL
    """
    params: list[Any] = []
    if lectures:
        placeholders = ",".join("?" for _ in lectures)
        sql += f" AND lecture IN ({placeholders})"
        params.extend(lectures)

    row = conn.execute(sql, tuple(params)).fetchone()
    return int(row["cnt"])


def generate_exam(
    conn: sqlite3.Connection,
    lectures: list[str],
    requested_count: int,
    allow_underfilled: bool,
    exam_duration_seconds: int = 2400,
) -> tuple[int, list[sqlite3.Row]]:
    sql = """
    SELECT *
    FROM questions
    WHERE is_active = 1
      AND question_type IN ('single_choice', 'true_false')
      AND options_json IS NOT NULL
    """
    params: list[Any] = []
    if lectures:
        placeholders = ",".join("?" for _ in lectures)
        sql += f" AND lecture IN ({placeholders})"
        params.extend(lectures)

    pool = conn.execute(sql, tuple(params)).fetchall()
    if len(pool) < requested_count and not allow_underfilled:
        raise ValueError(f"Only {len(pool)} eligible questions found; {requested_count} required.")

    sample_size = min(requested_count, len(pool))
    chosen = random.sample(pool, sample_size)

    cursor = conn.execute(
        """
        INSERT INTO exams (
            created_at,
            lecture_filter_json,
            question_count_requested,
            question_count_generated,
            exam_duration_seconds
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (utc_now(), json.dumps(lectures, ensure_ascii=False), requested_count, sample_size, exam_duration_seconds),
    )
    exam_id = int(cursor.lastrowid)

    for idx, row in enumerate(chosen, start=1):
        conn.execute(
            """
            INSERT INTO exam_questions (exam_id, question_order, question_id, source_hash)
            VALUES (?, ?, ?, ?)
            """,
            (exam_id, idx, row["id"], row["source_hash"]),
        )

    conn.commit()
    return exam_id, chosen


def get_exam_questions(conn: sqlite3.Connection, exam_id: int) -> list[sqlite3.Row]:
    rows = conn.execute(
        """
        SELECT
            eq.question_order,
            q.*
        FROM exam_questions eq
        LEFT JOIN questions q ON q.id = eq.question_id
        WHERE eq.exam_id = ?
        ORDER BY eq.question_order
        """,
        (exam_id,),
    ).fetchall()
    return rows


def submit_attempt(conn: sqlite3.Connection, exam_id: int, answers: dict[int, str]) -> int:
    exists = conn.execute("SELECT id FROM attempts WHERE exam_id = ?", (exam_id,)).fetchone()
    if exists:
        return int(exists["id"])

    questions = get_exam_questions(conn, exam_id)

    score = 0
    total = len(questions)

    cursor = conn.execute(
        """
        INSERT INTO attempts (exam_id, submitted_at, score, total)
        VALUES (?, ?, ?, ?)
        """,
        (exam_id, utc_now(), 0, total),
    )
    attempt_id = int(cursor.lastrowid)

    for row in questions:
        qid = row["id"]
        selected = answers.get(qid)
        correct_answer = row["answer_text"]
        is_correct = int((selected or "").strip() == (correct_answer or "").strip())
        score += is_correct

        snapshot = {
            "question_text": row["question_text"],
            "options": json.loads(row["options_json"] or "[]"),
            "answer_text": row["answer_text"],
            "explanation": row["explanation"],
            "lecture": row["lecture"],
            "question_type": row["question_type"],
            "question_order": row["question_order"],
        }

        conn.execute(
            """
            INSERT INTO attempt_answers (attempt_id, question_id, selected_option, is_correct, question_snapshot_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (attempt_id, qid, selected, is_correct, json.dumps(snapshot, ensure_ascii=False)),
        )

    conn.execute(
        "UPDATE attempts SET score = ? WHERE id = ?",
        (score, attempt_id),
    )

    conn.commit()
    return attempt_id


def get_attempt_summary(conn: sqlite3.Connection, attempt_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT a.*, e.lecture_filter_json
        FROM attempts a
        JOIN exams e ON e.id = a.exam_id
        WHERE a.id = ?
        """,
        (attempt_id,),
    ).fetchone()


def get_attempt_details(conn: sqlite3.Connection, attempt_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            eq.question_order,
            aa.selected_option,
            aa.is_correct,
            aa.question_snapshot_json,
            q.id AS q_exists,
            q.question_text,
            q.options_json,
            q.answer_text,
            q.explanation,
            q.lecture,
            q.question_type
        FROM attempt_answers aa
        JOIN attempts a ON a.id = aa.attempt_id
        JOIN exam_questions eq ON eq.exam_id = a.exam_id AND eq.question_id = aa.question_id
        LEFT JOIN questions q ON q.id = aa.question_id
        WHERE aa.attempt_id = ?
        ORDER BY eq.question_order
        """,
        (attempt_id,),
    ).fetchall()

    out: list[dict[str, Any]] = []
    for row in rows:
        snapshot = json.loads(row["question_snapshot_json"])
        if row["q_exists"] is None:
            data = {
                "question_text": snapshot.get("question_text", "[Question no longer exists in active bank]"),
                "options": snapshot.get("options", []),
                "answer_text": snapshot.get("answer_text", ""),
                "explanation": snapshot.get("explanation"),
                "lecture": snapshot.get("lecture", "Unknown"),
                "question_type": snapshot.get("question_type", "single_choice"),
                "from_snapshot": True,
            }
        else:
            data = {
                "question_text": row["question_text"],
                "options": json.loads(row["options_json"] or "[]"),
                "answer_text": row["answer_text"],
                "explanation": row["explanation"],
                "lecture": row["lecture"],
                "question_type": row["question_type"],
                "from_snapshot": False,
            }

        data["selected_option"] = row["selected_option"]
        data["is_correct"] = int(row["is_correct"])
        out.append(data)

    return out


def list_attempts(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
            a.id,
            a.submitted_at,
            a.score,
            a.total,
            e.lecture_filter_json
        FROM attempts a
        JOIN exams e ON e.id = a.exam_id
        ORDER BY a.id DESC
        """
    ).fetchall()


def get_stats_by_lecture(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
            COALESCE(q.lecture, 'Unknown') AS lecture,
            COUNT(*) AS total,
            SUM(aa.is_correct) AS correct,
            ROUND(100.0 * SUM(aa.is_correct) / COUNT(*), 2) AS accuracy
        FROM attempt_answers aa
        JOIN questions q ON q.id = aa.question_id
        GROUP BY COALESCE(q.lecture, 'Unknown')
        ORDER BY lecture
        """
    ).fetchall()


def get_stats_by_tag(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT aa.is_correct, q.tags_json
        FROM attempt_answers aa
        JOIN questions q ON q.id = aa.question_id
        """
    ).fetchall()

    stats: dict[str, dict[str, int]] = {}
    for row in rows:
        tags = json.loads(row["tags_json"] or "[]")
        if not tags:
            tags = ["untagged"]
        for tag in tags:
            if tag not in stats:
                stats[tag] = {"total": 0, "correct": 0}
            stats[tag]["total"] += 1
            stats[tag]["correct"] += int(row["is_correct"])

    out: list[dict[str, Any]] = []
    for tag, val in sorted(stats.items()):
        total = val["total"]
        correct = val["correct"]
        out.append(
            {
                "tag": tag,
                "total": total,
                "correct": correct,
                "accuracy": round((correct / total) * 100.0, 2) if total else 0.0,
            }
        )
    return out


def get_wrong_questions(conn: sqlite3.Connection, lecture_filter: str | None = None) -> list[sqlite3.Row]:
    sql = """
    SELECT
        q.id,
        q.lecture,
        q.question_text,
        q.options_json,
        q.answer_text,
        COUNT(*) AS wrong_count
    FROM attempt_answers aa
    JOIN questions q ON q.id = aa.question_id
    WHERE aa.is_correct = 0
    """
    params: list[Any] = []
    if lecture_filter:
        sql += " AND q.lecture = ?"
        params.append(lecture_filter)

    sql += " GROUP BY q.id, q.lecture, q.question_text, q.options_json, q.answer_text ORDER BY wrong_count DESC"
    return conn.execute(sql, tuple(params)).fetchall()


def create_wrongbook_exam(
    conn: sqlite3.Connection,
    requested_count: int,
    lecture_filter: str | None,
    exam_duration_seconds: int = 2400,
) -> tuple[int, list[sqlite3.Row]]:
    rows = get_wrong_questions(conn, lecture_filter)
    if not rows:
        raise ValueError("No wrong questions available yet.")

    pool = [
        conn.execute("SELECT * FROM questions WHERE id = ?", (row["id"],)).fetchone()
        for row in rows
    ]
    pool = [row for row in pool if row is not None]

    sample_size = min(requested_count, len(pool))
    chosen = random.sample(pool, sample_size)

    filters = [lecture_filter] if lecture_filter else []
    cursor = conn.execute(
        """
        INSERT INTO exams (
            created_at,
            lecture_filter_json,
            question_count_requested,
            question_count_generated,
            exam_duration_seconds
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (utc_now(), json.dumps(filters, ensure_ascii=False), requested_count, sample_size, exam_duration_seconds),
    )
    exam_id = int(cursor.lastrowid)

    for idx, row in enumerate(chosen, start=1):
        conn.execute(
            "INSERT INTO exam_questions (exam_id, question_order, question_id, source_hash) VALUES (?, ?, ?, ?)",
            (exam_id, idx, row["id"], row["source_hash"]),
        )

    conn.commit()
    return exam_id, chosen


def get_exam_meta(conn: sqlite3.Connection, exam_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM exams WHERE id = ?",
        (exam_id,),
    ).fetchone()


def get_history_export_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = list_attempts(conn)
    output: list[dict[str, Any]] = []
    for row in rows:
        output.append(
            {
                "attempt_id": row["id"],
                "submitted_at": row["submitted_at"],
                "score": row["score"],
                "total": row["total"],
                "accuracy_pct": round((row["score"] / row["total"]) * 100.0, 2) if row["total"] else 0.0,
                "lecture_scope": row["lecture_filter_json"],
            }
        )
    return output


def get_stats_export_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in get_stats_by_lecture(conn):
        rows.append(
            {
                "dimension": "lecture",
                "key": row["lecture"],
                "total": row["total"],
                "correct": row["correct"],
                "accuracy_pct": row["accuracy"],
            }
        )

    for row in get_stats_by_tag(conn):
        rows.append(
            {
                "dimension": "tag",
                "key": row["tag"],
                "total": row["total"],
                "correct": row["correct"],
                "accuracy_pct": row["accuracy"],
            }
        )
    return rows