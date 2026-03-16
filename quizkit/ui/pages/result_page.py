from __future__ import annotations

import time

import streamlit as st

from quizkit.application.llm_service import llm_build_attempt_recommendation
from quizkit.application.quiz_service import generate_exam, get_attempt_details, get_attempt_summary
from quizkit.ui.context import UIContext
from quizkit.ui.helpers import format_question_type
from quizkit.ui.state import goto


def render_result(ctx: UIContext) -> None:
    cfg = ctx.cfg
    conn = ctx.conn

    st.header("Result")

    attempt_id = st.session_state.get("current_attempt_id")
    if not attempt_id:
        st.info("No attempt found. Complete an exam first.")
        return

    summary = get_attempt_summary(conn, attempt_id)
    if not summary:
        st.error("Attempt not found.")
        return

    st.success(f"Score: {summary['score']}/{summary['total']}")
    st.caption(f"Submitted at: {summary['submitted_at']}")

    if cfg.llm and cfg.llm.enabled:
        if st.button("Generate Study Recommendation", use_container_width=True):
            with st.spinner("Generating recommendation based on wrong answers..."):
                try:
                    recommendation = llm_build_attempt_recommendation(conn, cfg.llm, int(attempt_id))
                    st.session_state["last_llm_recommendation"] = recommendation
                except ValueError as err:
                    st.error(str(err))

        recommendation = st.session_state.get("last_llm_recommendation")
        if recommendation:
            st.markdown("### LLM Study Recommendation")
            st.markdown(recommendation)

    details = get_attempt_details(conn, attempt_id)
    for idx, item in enumerate(details, start=1):
        st.markdown(f"### Q{idx}")
        st.caption(f"Type: {format_question_type(item.get('question_type'))} | Lecture: {item.get('lecture', 'Unknown')}")
        st.write(item["question_text"])
        st.write(f"Your answer: {item['selected_option'] or 'No answer'}")
        st.write(f"Correct answer: {item['answer_text']}")
        if item["is_correct"]:
            st.success("Correct")
        else:
            st.error("Incorrect")
        if item.get("explanation"):
            st.caption(f"Explanation: {item['explanation']}")
        if item.get("from_snapshot"):
            st.caption("This question is shown from historical snapshot because source question no longer exists.")

    col1, col2 = st.columns([1, 1])
    with col1:
        if st.button("Try another exam (same range)"):
            lectures = st.session_state.get("current_exam_lectures", [])
            try:
                exam_id, _ = generate_exam(conn, lectures, cfg.exam_question_count, cfg.allow_underfilled_exam)
                st.session_state["current_exam_id"] = exam_id
                st.session_state["current_exam_duration_seconds"] = cfg.exam_duration_minutes * 60
                st.session_state["current_exam_started_at"] = int(time.time())
                st.session_state["current_answers"] = {}
                st.session_state["current_attempt_id"] = None
                goto("exam")
            except ValueError as err:
                st.error(str(err))

    with col2:
        if st.button("Go to Wrongbook"):
            goto("wrongbook")
