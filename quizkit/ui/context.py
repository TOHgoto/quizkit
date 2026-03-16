from __future__ import annotations

from dataclasses import dataclass
import sqlite3

from quizkit.config import AppConfig


@dataclass(frozen=True)
class UIContext:
    cfg: AppConfig
    conn: sqlite3.Connection
