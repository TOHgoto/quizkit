from __future__ import annotations

import json
import time

import streamlit as st

from quizkit.application.quiz_service import get_exam_meta, get_exam_questions, submit_attempt
from quizkit.ui.context import UIContext
from quizkit.ui.helpers import format_question_type, render_countdown
from quizkit.ui.state import goto


def render_exam(ctx: UIContext) -> None:
    cfg = ctx.cfg
    conn = ctx.conn

    st.header("Exam")
    exam_id = st.session_state.get("current_exam_id")
    if not exam_id:
        st.info("No active exam yet. Go to Home and generate one first.")
        return

    existing_attempt = conn.execute("SELECT id FROM attempts WHERE exam_id = ?", (exam_id,)).fetchone()
    if existing_attempt:
        st.warning("This exam was already submitted. Answers are locked.")
        st.session_state["current_attempt_id"] = int(existing_attempt["id"])
        if st.button("View Result"):
            goto("result")
        return

    rows = get_exam_questions(conn, exam_id)
    if not rows:
        st.error("Exam has no questions.")
        return

    exam_meta = get_exam_meta(conn, exam_id)
    duration_seconds = int(
        st.session_state.get("current_exam_duration_seconds")
        or (exam_meta["exam_duration_seconds"] if exam_meta and "exam_duration_seconds" in exam_meta.keys() else cfg.exam_duration_minutes * 60)
    )
    if st.session_state.get("current_exam_started_at") is None:
        st.session_state["current_exam_started_at"] = int(time.time())
    started_at = int(st.session_state["current_exam_started_at"])
    deadline = started_at + duration_seconds
    remaining = max(0, deadline - int(time.time()))

    st.caption(f"Duration: {duration_seconds // 60} minute(s)")
    render_countdown(deadline)
    if remaining <= 0:
        st.warning("Time is up. You can still submit this attempt manually.")

    answers = st.session_state.get("current_answers", {})
    hints = st.session_state.get("current_hints", {})

    for row in rows:
        qid = int(row["id"])
        st.subheader(f"Q{row['question_order']}")
        st.caption(f"Type: {format_question_type(row['question_type'])} | Lecture: {row['lecture']}")
        st.write(row["question_text"])

        options = json.loads(row["options_json"] or "[]")
        
        if row["question_type"] == 'short_answer':
            answers[qid] = st.text_area("Your Answer", value=answers.get(qid, ""), key=f"exam_q_{qid}")
        elif options:
            default_index = None
            if qid in answers and answers[qid] in options:
                default_index = options.index(answers[qid])

            selected = st.radio(
                "Choose one option",
                options,
                index=default_index,
                key=f"exam_q_{qid}",
            )
            answers[qid] = selected
        else:
            st.caption("No options available for this question.")

        # Hint Button
        if cfg.llm and cfg.llm.enabled and cfg.llm.enable_hints:
            if qid in hints:
                st.info(f"💡 Hint: {hints[qid]}")
            else:
                if st.button(f"Get Hint for Q{row['question_order']}", key=f"hint_{qid}"):
                    from quizkit.application.llm_service import llm_get_question_hint
                    with st.spinner("Generating hint..."):
                        try:
                            # Pass current state if needed
                            res = llm_get_question_hint(
                                conn, cfg.llm, row["question_text"], options, row["answer_text"], {}
                            )
                            st.session_state.setdefault("current_hints", {})[qid] = res["hint"]
                            st.rerun()
                        except Exception as e:
                            st.error(f"Hint failed: {e}")

    st.session_state["current_answers"] = answers

    if st.button("Submit", type="primary"):
        with st.spinner("Submitting and grading..."):
            attempt_id = submit_attempt(conn, exam_id, answers, llm_cfg=cfg.llm)
            st.session_state["current_attempt_id"] = attempt_id
            goto("result")
