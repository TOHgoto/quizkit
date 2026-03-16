from __future__ import annotations

import json
import random
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any

from quizkit.domain.parser import ParsedQuestion, file_hash, lecture_from_path, parse_markdown_file


from quizkit.application.common import get_attempt_details, get_attempt_summary, utc_now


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


def get_all_scanned_lectures(conn: sqlite3.Connection) -> list[str]:
    """Returns all lecture names found in lecture_sources, even those without questions."""
    rows = conn.execute("SELECT source_path FROM lecture_sources").fetchall()
    lectures = set()
    for row in rows:
        lectures.add(lecture_from_path(row["source_path"]))
    return sorted(list(lectures))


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
def get_lecture_source_path(conn: sqlite3.Connection, lecture_name: str) -> str | None:
    # 1. Try questions table (fastest and handles aliasing like Lecture2-3)
    row = conn.execute(
        "SELECT DISTINCT source_path FROM questions WHERE lecture = ? AND is_active = 1 LIMIT 1",
        (lecture_name,),
    ).fetchone()
    if row:
        return row["source_path"]
    
    # 2. Try lecture_sources table (fallback for empty lectures)
    rows = conn.execute("SELECT source_path FROM lecture_sources").fetchall()
    for r in rows:
        if lecture_from_path(r["source_path"]) == lecture_name:
            return r["source_path"]
            
    return None


def count_eligible_questions(conn: sqlite3.Connection, lectures: list[str], include_short_answer: bool = False) -> int:
    types = ['single_choice', 'true_false']
    if include_short_answer:
        types.append('short_answer')
    
    placeholders = ",".join("?" for _ in types)
    sql = f"""
    SELECT COUNT(*) AS cnt
    FROM questions
    WHERE is_active = 1
      AND question_type IN ({placeholders})
    """
    params: list[Any] = list(types)
    
    if lectures:
        lec_placeholders = ",".join("?" for _ in lectures)
        sql += f" AND lecture IN ({lec_placeholders})"
        params.extend(lectures)

    row = conn.execute(sql, tuple(params)).fetchone()
    return int(row["cnt"])


def generate_exam(
    conn: sqlite3.Connection,
    lectures: list[str],
    requested_count: int,
    allow_underfilled: bool,
    exam_duration_seconds: int = 2400,
    include_short_answer: bool = False,
) -> tuple[int, list[sqlite3.Row]]:
    types = ['single_choice', 'true_false']
    if include_short_answer:
        types.append('short_answer')
    
    placeholders = ",".join("?" for _ in types)
    sql = f"""
    SELECT *
    FROM questions
    WHERE is_active = 1
      AND question_type IN ({placeholders})
    """
    params: list[Any] = list(types)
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


def import_ai_questions(conn: sqlite3.Connection, raw_items: list[dict], lecture_name: str, source_path: str) -> list[int]:
    """Imports raw AI generated questions into the database and returns their IDs."""
    ids = []
    # Use a specific prefix to distinguish AI generated questions
    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%d%H%M%S")
    source_hash = f"ai-gen-{ts}"
    
    for i, item in enumerate(raw_items):
        canonical_key = f"ai://{lecture_name}/{ts}/{i}"
        
        q = ParsedQuestion(
            canonical_key=canonical_key,
            source_path=source_path,
            source_hash=source_hash,
            question_no=None,
            lecture=lecture_name,
            question_type=item.get("type", "single_choice"),
            question_text=item["question"],
            options=item.get("options", []),
            answer_text=item["answer"],
            explanation=item.get("explanation"),
            tags=item.get("tags", []) + ["ai-generated"],
            difficulty=item.get("difficulty")
        )
        
        _upsert_question(conn, q)
        
        # Get the ID of the question we just inserted
        row = conn.execute("SELECT id FROM questions WHERE canonical_key = ? AND version = 1", (canonical_key,)).fetchone()
        if row:
            ids.append(row["id"])
            
    conn.commit()
    return ids


def create_exam_from_questions(conn: sqlite3.Connection, question_ids: list[int], lecture_name: str, duration_seconds: int) -> int:
    """Creates a formal exam entry from a specific list of question IDs."""
    filter_json = json.dumps([lecture_name], ensure_ascii=False)
    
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
        (utc_now(), filter_json, len(question_ids), len(question_ids), duration_seconds),
    )
    exam_id = int(cursor.lastrowid)
    
    for idx, qid in enumerate(question_ids, start=1):
        q_row = conn.execute("SELECT source_hash FROM questions WHERE id = ?", (qid,)).fetchone()
        sh = q_row["source_hash"] if q_row else "unknown"
        
        conn.execute(
            "INSERT INTO exam_questions (exam_id, question_order, question_id, source_hash) VALUES (?, ?, ?, ?)",
            (exam_id, idx, qid, sh),
        )
        
    conn.commit()
    return exam_id


def submit_attempt(
    conn: sqlite3.Connection, 
    exam_id: int, 
    answers: dict[int, str],
    llm_cfg: Any = None
) -> int:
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
        question_type = row["question_type"]
        
        is_correct = 0
        if question_type == 'short_answer':
            if llm_cfg and llm_cfg.enabled and llm_cfg.enable_grading:
                from quizkit.application.llm_service import llm_grade_short_answer
                try:
                    res = llm_grade_short_answer(
                        conn, llm_cfg, row["question_text"], correct_answer, selected or ""
                    )
                    is_correct = 1 if res["is_correct"] else 0
                    # We could also use the score here, but for now binary
                except Exception:
                    is_correct = 0 # Fallback
            else:
                is_correct = 0 # Manual grading needed or exact match?
        else:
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


# Removed duplicate get_attempt_summary and get_attempt_details (now in common.py)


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