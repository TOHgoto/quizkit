from __future__ import annotations

import streamlit as st


DEFAULT_PAGE = "home"


def init_state(default_exam_duration_seconds: int) -> None:
    defaults = {
        "page": DEFAULT_PAGE,
        "current_exam_id": None,
        "current_exam_lectures": [],
        "current_exam_duration_seconds": default_exam_duration_seconds,
        "current_exam_started_at": None,
        "current_answers": {},
        "current_attempt_id": None,
        "last_llm_optimizations": [],
        "last_llm_recommendation": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def goto(page: str) -> None:
    st.session_state["page"] = page
    st.rerun()
