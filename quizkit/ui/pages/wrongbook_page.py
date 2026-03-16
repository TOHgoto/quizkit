from __future__ import annotations

import time

import streamlit as st

from quizkit.application.quiz_service import create_wrongbook_exam, get_available_lectures, get_wrong_questions
from quizkit.ui.context import UIContext
from quizkit.ui.state import goto


def render_wrongbook(ctx: UIContext) -> None:
    cfg = ctx.cfg
    conn = ctx.conn

    st.header("Wrongbook")

    lectures = ["(All)"] + get_available_lectures(conn)
    selected = st.selectbox("Filter by lecture", lectures)
    lecture_filter = None if selected == "(All)" else selected

    rows = get_wrong_questions(conn, lecture_filter)
    if not rows:
        st.info("No wrong questions yet.")
        return

    st.write(f"Wrong questions count: {len(rows)}")
    for idx, row in enumerate(rows, start=1):
        st.markdown(f"### Wrong Q{idx} ({row['lecture']})")
        st.write(row["question_text"])
        st.write(f"Correct answer: {row['answer_text']}")
        st.caption(f"Wrong count: {row['wrong_count']}")

    practice_count = st.number_input("Practice wrong question count", min_value=1, max_value=100, value=min(cfg.exam_question_count, len(rows)))
    if st.button("Practice wrong questions"):
        try:
            exam_id, _ = create_wrongbook_exam(conn, int(practice_count), lecture_filter)
            st.session_state["current_exam_id"] = exam_id
            st.session_state["current_exam_lectures"] = [lecture_filter] if lecture_filter else []
            st.session_state["current_exam_duration_seconds"] = cfg.exam_duration_minutes * 60
            st.session_state["current_exam_started_at"] = int(time.time())
            st.session_state["current_answers"] = {}
            st.session_state["current_attempt_id"] = None
            goto("exam")
        except ValueError as err:
            st.error(str(err))
