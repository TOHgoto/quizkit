from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any


def utc_now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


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
        snapshot = json.loads(row["question_snapshot_json"]) if row["question_snapshot_json"] else {}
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
