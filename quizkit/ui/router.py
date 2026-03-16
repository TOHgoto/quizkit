from __future__ import annotations

import streamlit as st
from typing import Callable

from quizkit.ui.context import UIContext
from quizkit.ui.pages import (
    render_exam,
    render_history,
    render_home,
    render_result,
    render_stats,
    render_wrongbook,
)

PageRenderer = Callable[[UIContext], None]

PAGE_ROUTES: dict[str, PageRenderer] = {
    "home": render_home,
    "exam": render_exam,
    "result": render_result,
    "history": render_history,
    "stats": render_stats,
    "wrongbook": render_wrongbook,
}


def render_current_page(page: str, ctx: UIContext) -> None:
    renderer = PAGE_ROUTES.get(page)
    if renderer is None:
        st.error(f"Unknown page: {page}")
        return
    renderer(ctx)
