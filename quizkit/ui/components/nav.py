from __future__ import annotations

import streamlit as st

from quizkit.ui.state import goto


def render_nav() -> None:
    with st.sidebar:
        st.title("QuizKit")
        st.caption("Markdown-driven quiz platform")

        if st.button("Home / Generate Exam", use_container_width=True):
            goto("home")
        if st.button("Exam", use_container_width=True):
            goto("exam")
        if st.button("Result", use_container_width=True):
            goto("result")
        if st.button("History", use_container_width=True):
            goto("history")
        if st.button("Stats", use_container_width=True):
            goto("stats")
        if st.button("Wrongbook", use_container_width=True):
            goto("wrongbook")
