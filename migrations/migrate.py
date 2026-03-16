from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from quizkit.config import load_config
from quizkit.infrastructure.db import get_connection, run_migrations



def main() -> None:
    cfg = load_config()
    conn = get_connection(cfg.db_path)
    try:
        run_migrations(conn)
        conn.commit()
        print(f"Migration complete. DB: {cfg.db_path}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
