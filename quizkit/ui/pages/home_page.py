from __future__ import annotations

import streamlit as st
import time
import json
from pathlib import Path

from quizkit.application.llm_service import (
    get_draft_summary,
    get_recent_llm_audit,
    llm_apply_optimizations_to_drafts,
    llm_generate_missing_explanations,
    llm_optimize_questions,
    llm_generate_questions_from_markdown,
)
from quizkit.application.quiz_service import (
    count_eligible_questions,
    create_exam_from_questions,
    generate_exam,
    get_all_scanned_lectures,
    get_available_lectures,
    get_lecture_source_path,
    import_ai_questions,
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

    all_lectures = get_all_scanned_lectures(conn)
    selected_lectures = st.multiselect("Select lecture range", options=all_lectures, default=all_lectures)

    quick_nums = sorted({num for lecture in all_lectures for num in lecture_numbers(lecture) if 1 <= num <= 20})
    selected_nums = st.multiselect(
        "Quick select (Lecture1-Lecture20)",
        options=quick_nums,
        format_func=lambda x: f"Lecture{x}",
    )
    if selected_nums:
        selected_set = set(selected_nums)
        selected_lectures = [lec for lec in all_lectures if set(lecture_numbers(lec)) & selected_set]
        st.caption(f"Quick select matched {len(selected_lectures)} lecture group(s).")

    count = st.number_input("Question count", min_value=1, max_value=100, value=cfg.exam_question_count, step=1)
    duration_minutes = st.number_input(
        "Exam duration (minutes)",
        min_value=1,
        max_value=180,
        value=cfg.exam_duration_minutes,
        step=1,
    )

    include_sa = False
    if cfg.llm and cfg.llm.enabled and cfg.llm.enable_grading:
        include_sa = st.checkbox("Include Short Answer questions (will be AI-graded)", value=False)

    eligible = count_eligible_questions(conn, selected_lectures, include_short_answer=include_sa)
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
                include_short_answer=include_sa,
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

    st.divider()
    st.subheader("💡 AI Question Generator")
    if not cfg.llm.enable_question_generation:
        st.info("Question generation is disabled. Set llm.enable_question_generation=true.")
    else:
        gen_col1, gen_col2 = st.columns([1, 1])
        with gen_col1:
            # Multi-lecture selection
            all_options = get_all_scanned_lectures(conn)
            target_lectures = st.multiselect("Select lectures to generate from", options=all_options, default=[all_options[0]] if all_options else [])
            
            # Question types selection
            all_types = ["single_choice", "true_false", "multiple_choice"]
            target_types = st.multiselect("Question types to include", options=all_types, default=["single_choice", "true_false"])
            
            gen_count = st.slider("Number of questions to generate", 1, 10, 3)
            
        if st.button("✨ Generate New Questions"):
            if not target_lectures:
                st.warning("Please select at least one lecture.")
                return
            
            with st.spinner(f"Generating {gen_count} questions from {', '.join(target_lectures)}..."):
                all_content = []
                valid_paths = []
                for lecture in target_lectures:
                    path_str = get_lecture_source_path(conn, lecture)
                    if path_str:
                        lecture_file = Path(path_str)
                        if lecture_file.exists():
                            content = lecture_file.read_text(encoding="utf-8")
                            # Add a delimiter between files
                            all_content.append(f"--- SOURCE: {lecture} ---\n{content}")
                            valid_paths.append(str(lecture_file.resolve()))
                
                if not all_content:
                    st.error("Could not find any source files for the selected lectures.")
                    return

                try:
                    aggregated_content = "\n\n".join(all_content)
                    new_items = llm_generate_questions_from_markdown(
                        conn, cfg.llm, aggregated_content, gen_count, question_types=target_types
                    )
                    st.session_state["last_generated_questions"] = new_items
                    st.session_state["last_generated_lecture"] = ", ".join(target_lectures)
                    st.session_state["last_generated_source_path"] = valid_paths[0] if valid_paths else "mixed"
                    st.session_state["gen_interactive_answers"] = {} # Clear previous answers
                    st.session_state["gen_show_results"] = False # Reset feedback
                    st.success(f"Generated {len(new_items)} questions.")
                except Exception as e:
                    st.error(f"Generation failed: {e}")

    generated = st.session_state.get("last_generated_questions", [])
    if generated:
        st.success(f"Successfully generated {len(generated)} questions.")
        
        for i, item in enumerate(generated):
            with st.container(border=True):
                st.markdown(f"#### Q{i+1}: {item['question']}")
                
                # Prettify options - case insensitive and handle variations
                qtype = item.get('type', '').lower()
                user_ans = None
                
                if 'choice' in qtype or 'multiple' in qtype or 'select' in qtype:
                    # Interactive Choice
                    user_ans = st.radio(
                        "Choose your answer",
                        options=item['options'],
                        key=f"gen_ans_{i}",
                        index=None # No default selection
                    )
                elif 'true' in qtype or 'false' in qtype:
                    user_ans = st.radio(
                        "Choose your answer",
                        options=["True", "False"],
                        key=f"gen_ans_{i}",
                        index=None
                    )
                else:
                    user_ans = st.text_area("Your answer", key=f"gen_ans_{i}")

                if st.session_state.get("gen_show_results"):
                    if user_ans:
                        if str(user_ans).strip().lower() == str(item['answer']).strip().lower():
                            st.success("Correct!")
                        else:
                            st.error(f"Incorrect. The correct answer is: {item['answer']}")
                    else:
                        st.warning("No answer provided.")
                
                st.caption(f"Type: {item['type']} | Difficulty: {item.get('difficulty', 'N/A')}")
                
                # Hide answer and explanation
                with st.expander("Show Answer & Explanation"):
                    st.markdown(f"**Correct Answer:** {item['answer']}")
                    if item['explanation']:
                        st.info(f"**Explanation:**\n\n{item['explanation']}")
                    
                    # Add Source Attribution
                    source_name = st.session_state.get("last_generated_lecture", "Unknown")
                    st.caption(f"Source: {source_name}")
                    if item.get("tags"):
                        st.caption(f"Tags: {', '.join(item['tags'])}")

        # Actions for generated questions
        act_col1, act_col2, act_col3 = st.columns([1, 1, 1])
        with act_col1:
            if st.button("🚀 Start Formal Exam", type="primary", use_container_width=True):
                lecture_name = st.session_state.get("last_generated_lecture", "AI Generation")
                source_path = st.session_state.get("last_generated_source_path", "unknown")
                try:
                    q_ids = import_ai_questions(conn, generated, lecture_name, source_path)
                    exam_id = create_exam_from_questions(conn, q_ids, lecture_name, cfg.exam_duration_minutes * 60)
                    
                    st.session_state["current_exam_id"] = exam_id
                    st.session_state["current_exam_lectures"] = [lecture_name]
                    st.session_state["current_exam_duration_seconds"] = cfg.exam_duration_minutes * 60
                    st.session_state["current_exam_started_at"] = int(time.time())
                    st.session_state["current_answers"] = {}
                    st.session_state["current_attempt_id"] = None
                    goto("exam")
                    st.rerun()
                except Exception as e:
                    st.error(f"Failed to start exam: {e}")
        
        with act_col2:
            if st.button("✅ Check Preview Answers", use_container_width=True):
                st.session_state["gen_show_results"] = True
                st.rerun()

        with act_col3:
            if st.button("🔄 Clear & Skip", use_container_width=True):
                st.session_state["last_generated_questions"] = []
                st.session_state["gen_show_results"] = False
                st.rerun()

        # Special Markdown Output for easy copy-paste
        with st.expander("📝 Get Markdown block for your lectures"):
            st.write("Copy this block and paste it into your Markdown files:")
            md_output = ""
            for item in generated:
                md_output += f":::quiz\n"
                md_output += f"question: {item['question']}\n"
                md_output += f"type: {item['type']}\n"
                if item['options']:
                    md_output += f"options: {json.dumps(item['options'], ensure_ascii=False)}\n"
                md_output += f"answer: {item['answer']}\n"
                if item['explanation']:
                    md_output += f"explanation: {item['explanation']}\n"
                if item.get('tags'):
                    md_output += f"tags: {json.dumps(item['tags'], ensure_ascii=False)}\n"
                md_output += ":::\n\n"
            st.code(md_output, language="markdown")

    st.divider()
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
        st.dataframe(audit_rows, width="stretch")
    else:
        st.caption("No LLM audit logs yet.")

    st.markdown("#### Draft Summary")
    draft_rows = get_draft_summary(conn)
    if draft_rows:
        st.dataframe(draft_rows, width="stretch")
    else:
        st.caption("No drafts yet.")
