from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = Path(
    os.environ.get("THINKFORGE_DB_PATH", ROOT_DIR / "data" / "thinkforge.db")
).expanduser()


def _connect(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def init_db(db_path: Path = DEFAULT_DB_PATH) -> None:
    # sqlite3.Connection's context manager commits/rolls back but does not
    # close the handle. Explicit closing matters on Windows, where open WAL
    # database handles prevent temporary database files from being removed.
    with closing(_connect(db_path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                plc_connected INTEGER NOT NULL DEFAULT 1,
                system_start INTEGER NOT NULL,
                conveyor_run INTEGER NOT NULL,
                active_speed_mm_s INTEGER NOT NULL,
                proposed_speed_mm_s INTEGER NOT NULL,
                production_count INTEGER NOT NULL,
                e_stop INTEGER NOT NULL,
                fault_s2 INTEGER NOT NULL,
                ai_speed_rejected INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                event_type TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'INFO',
                details TEXT NOT NULL DEFAULT '',
                active_speed_mm_s INTEGER,
                production_count INTEGER
            );

            CREATE TABLE IF NOT EXISTS optimizer_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                strategy TEXT NOT NULL,
                cost_j REAL NOT NULL,
                proposed_speed_mm_s INTEGER NOT NULL,
                throughput_pph REAL NOT NULL,
                energy_per_part_wh REAL NOT NULL,
                avg_wait_s REAL NOT NULL,
                max_queue INTEGER NOT NULL,
                makespan_s REAL NOT NULL,
                downtime_s REAL NOT NULL
            );
            """
        )
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(telemetry)").fetchall()}
        if "plc_connected" not in cols:
            conn.execute("ALTER TABLE telemetry ADD COLUMN plc_connected INTEGER NOT NULL DEFAULT 1;")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def log_telemetry(state: dict[str, Any], db_path: Path = DEFAULT_DB_PATH) -> None:
    with closing(_connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO telemetry (
                ts, plc_connected, system_start, conveyor_run, active_speed_mm_s,
                proposed_speed_mm_s, production_count, e_stop,
                fault_s2, ai_speed_rejected
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _utc_now(),
                int(bool(state.get("plc_connected", True))),
                int(bool(state.get("system_start", False))),
                int(bool(state.get("conveyor_run", False))),
                int(state.get("active_speed_mm_s", 350)),
                int(state.get("proposed_speed_mm_s", 350)),
                int(state.get("production_count", 0)),
                int(bool(state.get("e_stop", False))),
                int(bool(state.get("fault_s2", False))),
                int(bool(state.get("ai_speed_rejected", False))),
            ),
        )


def log_event(
    event_type: str,
    details: str = "",
    severity: str = "INFO",
    active_speed_mm_s: int | None = None,
    production_count: int | None = None,
    db_path: Path = DEFAULT_DB_PATH,
) -> None:
    with closing(_connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO events (
                ts, event_type, severity, details, active_speed_mm_s, production_count
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (_utc_now(), event_type, severity, details, active_speed_mm_s, production_count),
        )


def log_optimizer_run(result: dict[str, Any], db_path: Path = DEFAULT_DB_PATH) -> None:
    metrics = result.get("optimized") or result.get("metrics") or {}
    with closing(_connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO optimizer_runs (
                ts, strategy, cost_j, proposed_speed_mm_s, throughput_pph,
                energy_per_part_wh, avg_wait_s, max_queue, makespan_s, downtime_s
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _utc_now(),
                str(result.get("strategy", "Unknown")),
                float(result.get("cost_j", 1.0)),
                int(result.get("best_speed_mm_s", 350)),
                float(metrics.get("throughput_pph", 0.0)),
                float(metrics.get("energy_per_part_wh", 0.0)),
                float(metrics.get("avg_wait_s", 0.0)),
                int(metrics.get("max_queue", 0)),
                float(metrics.get("makespan_s", 0.0)),
                float(metrics.get("downtime_s", 0.0)),
            ),
        )


def get_latest_telemetry(db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    if not db_path.exists():
        return None
    with closing(_connect(db_path)) as conn, conn:
        row = conn.execute("SELECT * FROM telemetry ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None


def get_telemetry_history(limit: int = 200, db_path: Path = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    if not db_path.exists():
        return []
    with closing(_connect(db_path)) as conn, conn:
        rows = conn.execute(
            "SELECT * FROM telemetry ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [dict(r) for r in reversed(rows)]


def get_recent_events(limit: int = 50, db_path: Path = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    if not db_path.exists():
        return []
    with closing(_connect(db_path)) as conn, conn:
        rows = conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [dict(r) for r in rows]


def get_optimizer_runs(limit: int = 20, db_path: Path = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    if not db_path.exists():
        return []
    with closing(_connect(db_path)) as conn, conn:
        rows = conn.execute(
            "SELECT * FROM optimizer_runs ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [dict(r) for r in rows]


if __name__ == "__main__":
    init_db()
    print(f"SQLite WAL historian initialized at: {DEFAULT_DB_PATH}")
