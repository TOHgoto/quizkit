from __future__ import annotations

import streamlit as st

from quizkit.config import load_config
from quizkit.infrastructure.db import get_connection, init_db
from quizkit.ui.components import render_nav
from quizkit.ui.context import UIContext
from quizkit.ui.router import render_current_page
from quizkit.ui.state import init_state


st.set_page_config(page_title="QuizKit", layout="wide")

cfg = load_config()
conn = get_connection(cfg.db_path)
init_db(conn)
ctx = UIContext(cfg=cfg, conn=conn)


def main() -> None:
    init_state(default_exam_duration_seconds=cfg.exam_duration_minutes * 60)
    render_nav()
    render_current_page(st.session_state["page"], ctx)


if __name__ == "__main__":
    main()
