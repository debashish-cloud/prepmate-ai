"""
Database layer for PrepMate AI (SQLite with foreign keys enforced).
"""

import os
import time
import sqlite3
from pathlib import Path
from contextlib import contextmanager

DB_PATH = Path(os.getenv("PREPMATE_DB_PATH", Path(__file__).parent / "prepmate.db"))


@contextmanager
def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    """Idempotently create all 5 PrepMate AI tables."""
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                daily_requests_used INTEGER NOT NULL DEFAULT 0,
                quota_reset_date TEXT NOT NULL,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                chunk_count INTEGER NOT NULL,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS interview_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                doc_id TEXT REFERENCES documents(id) ON DELETE SET NULL,
                target_role TEXT NOT NULL,
                avg_score REAL DEFAULT 0.0,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS interview_turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL REFERENCES interview_sessions(id) ON DELETE CASCADE,
                turn_number INTEGER NOT NULL,
                question TEXT NOT NULL,
                user_answer TEXT,
                score INTEGER,
                feedback TEXT
            );

            CREATE TABLE IF NOT EXISTS usage_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                endpoint TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                cost_usd REAL NOT NULL,
                timestamp REAL NOT NULL
            );
            """
        )


def get_db_summary() -> dict:
    """Return table list, row counts, and DB file size for health/metrics."""
    with get_connection() as conn:
        tables = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        usage = conn.execute(
            """
            SELECT COUNT(*), COALESCE(SUM(input_tokens), 0),
                   COALESCE(SUM(output_tokens), 0), COALESCE(SUM(cost_usd), 0.0)
            FROM usage_logs
            """
        ).fetchone()

    db_bytes = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    return {
        "tables": tables,
        "db_storage_bytes": db_bytes,
        "total_logged_requests": usage[0],
        "total_input_tokens": usage[1],
        "total_output_tokens": usage[2],
        "total_llm_cost_usd": round(usage[3], 7),
    }


def log_usage(user_id: str, endpoint: str, input_tokens: int, output_tokens: int):
    """Persist per-request Gemini token usage and USD cost to usage_logs."""
    cost_usd = (input_tokens / 1_000_000) * 0.075 + (output_tokens / 1_000_000) * 0.30
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO usage_logs (user_id, endpoint, input_tokens, output_tokens, cost_usd, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, endpoint, input_tokens, output_tokens, cost_usd, time.time()),
        )
