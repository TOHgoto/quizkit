from __future__ import annotations

import csv
import re
from io import StringIO

from streamlit.components.v1 import html


def format_question_type(question_type: str | None) -> str:
    q_type = (question_type or "single_choice").lower()
    if q_type == "true_false":
        return "True/False"
    if q_type == "single_choice":
        return "Single Choice"
    if q_type == "short_answer":
        return "Short Answer"
    return q_type.replace("_", " ").title()


def lecture_numbers(lecture_label: str) -> list[int]:
    return [int(x) for x in re.findall(r"lecture\s*(\d+)", lecture_label, flags=re.IGNORECASE)]


def render_countdown(deadline_ts: int) -> None:
    html(
        f"""
        <div id=\"quiz-countdown\" style=\"font-family: sans-serif; font-size: 18px; font-weight: 700;\">Time left: --:--</div>
        <script>
        const deadline = {deadline_ts} * 1000;
        const el = document.getElementById("quiz-countdown");
        function tick() {{
          const now = Date.now();
          const diff = Math.max(0, Math.floor((deadline - now) / 1000));
          const m = Math.floor(diff / 60).toString().padStart(2, "0");
          const s = (diff % 60).toString().padStart(2, "0");
          el.innerText = `Time left: ${{m}}:${{s}}`;
          el.style.color = diff <= 60 ? "#b42318" : "#0f172a";
        }}
        tick();
        setInterval(tick, 1000);
        </script>
        """,
        height=48,
    )


def rows_to_csv_bytes(rows: list[dict]) -> bytes:
    if not rows:
        return b""
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")
