import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DB_PATH = Path(__file__).resolve().parent / "triage.db"


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT UNIQUE NOT NULL,
                sender TEXT NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                category TEXT NOT NULL,
                priority TEXT NOT NULL,
                sentiment TEXT NOT NULL,
                language TEXT NOT NULL,
                summary TEXT NOT NULL,
                sla TEXT NOT NULL,
                status TEXT NOT NULL,
                route TEXT NOT NULL,
                notion_url TEXT NOT NULL DEFAULT '',
                slack_sent INTEGER NOT NULL DEFAULT 0,
                reply_draft TEXT NOT NULL DEFAULT '',
                latency_ms INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )


def compute_fingerprint(sender: str, subject: str, body: str) -> str:
    raw = f"{sender.strip().lower()}|{subject.strip()}|{body.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get_by_fingerprint(fingerprint: str) -> Optional[Dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute(
            "SELECT * FROM tickets WHERE fingerprint = ?", (fingerprint,)
        ).fetchone()
    return dict(row) if row else None


def save_record(data: Dict[str, Any]) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with _conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO tickets (
                fingerprint, sender, subject, body, category, priority,
                sentiment, language, summary, sla, status, route,
                notion_url, slack_sent, reply_draft, latency_ms, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["fingerprint"],
                data["sender"],
                data["subject"],
                data["body"],
                data["category"],
                data["priority"],
                data["sentiment"],
                data["language"],
                data["summary"],
                data["sla"],
                data["status"],
                data["route"],
                data["notion_url"],
                1 if data["slack_sent"] else 0,
                data["reply_draft"],
                data["latency_ms"],
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM tickets WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return dict(row)


def list_recent(limit: int = 10) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, sender, subject, category, priority, sentiment,
                   language, sla, status, route, notion_url, slack_sent,
                   latency_ms, created_at
            FROM tickets
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]
