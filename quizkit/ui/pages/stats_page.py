from __future__ import annotations

from datetime import datetime

import streamlit as st

from quizkit.application.quiz_service import get_stats_by_lecture, get_stats_by_tag, get_stats_export_rows
from quizkit.ui.context import UIContext
from quizkit.ui.helpers import rows_to_csv_bytes


def render_stats(ctx: UIContext) -> None:
    conn = ctx.conn

    st.header("Stats")

    by_lecture = get_stats_by_lecture(conn)
    st.subheader("By Lecture")
    if by_lecture:
        st.dataframe(by_lecture, use_container_width=True)
    else:
        st.info("No stats yet.")

    by_tag = get_stats_by_tag(conn)
    st.subheader("By Tag")
    if by_tag:
        st.dataframe(by_tag, use_container_width=True)
    else:
        st.info("No tag stats yet.")

    export_rows = get_stats_export_rows(conn)
    export_csv = rows_to_csv_bytes(export_rows)
    st.download_button(
        label="Export stats CSV",
        data=export_csv,
        file_name=f"stats_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
        mime="text/csv",
        disabled=not export_rows,
    )
