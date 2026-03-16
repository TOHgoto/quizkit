from __future__ import annotations

from datetime import datetime

import streamlit as st

from quizkit.application.quiz_service import get_attempt_details, get_history_export_rows, list_attempts
from quizkit.ui.context import UIContext
from quizkit.ui.helpers import format_question_type, rows_to_csv_bytes


def render_history(ctx: UIContext) -> None:
    conn = ctx.conn

    st.header("History")

    attempts = [dict(r) for r in list_attempts(conn)]
    if not attempts:
        st.info("No attempts yet.")
        return

    selected = st.selectbox(
        "Select attempt",
        options=attempts,
        format_func=lambda r: f"Attempt #{r['id']} | {r['score']}/{r['total']} | {r['submitted_at']}",
    )

    st.write(f"Lecture scope: {selected['lecture_filter_json']}")
    details = get_attempt_details(conn, int(selected["id"]))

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

    history_rows = get_history_export_rows(conn)
    history_csv = rows_to_csv_bytes(history_rows)
    st.download_button(
        label="Export history CSV",
        data=history_csv,
        file_name=f"history_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
        mime="text/csv",
        disabled=not history_rows,
    )
