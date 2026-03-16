from __future__ import annotations

import streamlit as st
import time

from quizkit.application.llm_service import (
    get_draft_summary,
    get_recent_llm_audit,
    llm_apply_optimizations_to_drafts,
    llm_generate_missing_explanations,
    llm_optimize_questions,
)
from quizkit.application.quiz_service import (
    count_eligible_questions,
    generate_exam,
    get_available_lectures,
    reindex_lectures,
)
from quizkit.ui.context import UIContext
from quizkit.ui.helpers import lecture_numbers
from quizkit.ui.state import goto


def render_home(ctx: UIContext) -> None:
    cfg = ctx.cfg
    conn = ctx.conn

    st.header("Generate Exam")

    st.write(f"Config file: {cfg.config_file_path or 'Not found (using defaults/env only)'}")
    st.write(f"Lecture directory: {cfg.lecture_dir}")
    st.write(f"DB path: {cfg.db_path}")
    if cfg.llm and cfg.llm.enabled:
        st.write(f"LLM: enabled | provider={cfg.llm.provider} | model={cfg.llm.model}")
    else:
        st.write("LLM: disabled")

    col1, _ = st.columns([1, 1])
    with col1:
        if st.button("Reindex Lectures"):
            if not cfg.lecture_dir.exists():
                st.error(f"Lecture directory not found: {cfg.lecture_dir}")
            else:
                stats = reindex_lectures(conn, cfg.lecture_dir)
                st.success(
                    f"Indexed. Scanned={stats['files_scanned']}, reparsed={stats['files_reparsed']}, upserted={stats['questions_upserted']}"
                )

    lectures = get_available_lectures(conn)
    selected_lectures = st.multiselect("Select lecture range", options=lectures, default=lectures)

    quick_nums = sorted({num for lecture in lectures for num in lecture_numbers(lecture) if 1 <= num <= 8})
    selected_nums = st.multiselect(
        "Quick select (Lecture1-Lecture8)",
        options=quick_nums,
        format_func=lambda x: f"Lecture{x}",
    )
    if selected_nums:
        selected_set = set(selected_nums)
        selected_lectures = [lec for lec in lectures if set(lecture_numbers(lec)) & selected_set]
        st.caption(f"Quick select matched {len(selected_lectures)} lecture group(s).")

    count = st.number_input("Question count", min_value=1, max_value=100, value=cfg.exam_question_count, step=1)
    duration_minutes = st.number_input(
        "Exam duration (minutes)",
        min_value=1,
        max_value=180,
        value=cfg.exam_duration_minutes,
        step=1,
    )

    eligible = count_eligible_questions(conn, selected_lectures)
    st.info(f"Eligible questions in current range: {eligible}")

    if eligible < count and not cfg.allow_underfilled_exam:
        st.warning(
            f"Current scope has only {eligible} question(s), missing {count - eligible}. Adjust scope or reindex more content."
        )

    if st.button("Generate Exam", type="primary"):
        try:
            exam_id, _ = generate_exam(
                conn,
                selected_lectures,
                int(count),
                cfg.allow_underfilled_exam,
                int(duration_minutes) * 60,
            )
            st.session_state["current_exam_id"] = exam_id
            st.session_state["current_exam_lectures"] = selected_lectures
            st.session_state["current_exam_duration_seconds"] = int(duration_minutes) * 60
            st.session_state["current_exam_started_at"] = int(time.time())
            st.session_state["current_answers"] = {}
            st.session_state["current_attempt_id"] = None
            goto("exam")
        except ValueError as err:
            st.error(str(err))

    st.divider()
    st.subheader("LLM Tools (Manual Trigger)")
    if not cfg.llm or not cfg.llm.enabled:
        st.info("LLM is disabled. Set llm.enabled=true in config.yaml (or LLM_ENABLED=true).")
        return

    llm_limit = st.number_input("LLM batch size", min_value=1, max_value=200, value=min(20, eligible if eligible else 20), step=1)
    llm_limit = min(int(llm_limit), int(cfg.llm.max_batch_items))
    st.caption(f"Batch cap active: {cfg.llm.max_batch_items} items per run. Item retry: {cfg.llm.item_max_retries}")
    llm_col1, llm_col2 = st.columns(2)

    with llm_col1:
        if st.button("Optimize Questions (Preview)"):
            with st.spinner("Optimizing selected questions with LLM..."):
                try:
                    optimizations = llm_optimize_questions(
                        conn=conn,
                        llm_cfg=cfg.llm,
                        lectures=selected_lectures,
                        limit=llm_limit,
                    )
                    st.session_state["last_llm_optimizations"] = optimizations
                    success = sum(1 for item in optimizations if not item.get("error"))
                    st.success(f"Optimization finished: success={success}, failed={len(optimizations) - success}")
                except ValueError as err:
                    st.error(str(err))

    with llm_col2:
        if st.button("Generate Missing Explanations"):
            with st.spinner("Generating explanations for missing items..."):
                try:
                    result = llm_generate_missing_explanations(
                        conn=conn,
                        llm_cfg=cfg.llm,
                        lectures=selected_lectures,
                        limit=llm_limit,
                    )
                    st.success(
                        f"Explanation generation finished: requested={result['requested']}, updated={result['updated']}, failed={result['failed']}"
                    )
                    if result["errors"]:
                        with st.expander("Show failures"):
                            st.write(result["errors"])
                except ValueError as err:
                    st.error(str(err))

    optimizations = st.session_state.get("last_llm_optimizations", [])
    if optimizations:
        with st.expander("Last optimization preview", expanded=False):
            for item in optimizations:
                st.markdown(f"### QID {item['question_id']} | {item['lecture']}")
                st.write(item["question_text"])
                if item.get("error"):
                    st.error(item["error"])
                else:
                    st.markdown(item["optimized_text"])

        confirm_apply = st.checkbox("I confirm applying these optimization results into draft table")
        if st.button("Apply Optimizations to Draft DB", type="secondary"):
            if not confirm_apply:
                st.warning("Please check confirmation before applying drafts.")
            else:
                result = llm_apply_optimizations_to_drafts(conn, optimizations)
                st.success(
                    f"Draft apply done: created={result['created']}, skipped={result['skipped']}, failed={result['failed']}"
                )

    st.markdown("#### LLM Audit (Recent)")
    audit_rows = get_recent_llm_audit(conn, limit=50)
    if audit_rows:
        st.dataframe(audit_rows, use_container_width=True)
    else:
        st.caption("No LLM audit logs yet.")

    st.markdown("#### Draft Summary")
    draft_rows = get_draft_summary(conn)
    if draft_rows:
        st.dataframe(draft_rows, use_container_width=True)
    else:
        st.caption("No drafts yet.")
