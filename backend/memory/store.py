"""会话记忆 — SQLite 存对话历史 + 角色摘要。

表结构:
  session(id, persona_id, created_at, updated_at)
  message(id, session_id, role, content, tool_name, tool_args_json, created_at)
  summary(persona_id, summary_text, updated_at)  — 角色画像摘要,供下次启动注入
"""

from __future__ import annotations
import sqlite3
import json
import time
from pathlib import Path
from typing import Optional, Iterable
from utils.logger import get_logger

logger = get_logger("memory")


SCHEMA = """
CREATE TABLE IF NOT EXISTS session (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    persona_id  TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS message (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE,
    role        TEXT NOT NULL,          -- system / user / assistant / tool
    content     TEXT NOT NULL,
    tool_name   TEXT,
    tool_args   TEXT,                   -- JSON 字符串,可空
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_msg_session ON message(session_id, id);

CREATE TABLE IF NOT EXISTS summary (
    persona_id  TEXT PRIMARY KEY,
    summary     TEXT NOT NULL,
    updated_at  INTEGER NOT NULL
);
"""


class MemoryStore:
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.commit()
        logger.info("Memory store ready at %s", self.db_path)

    # ---- session ----

    def open_session(self, persona_id: str) -> int:
        now = int(time.time())
        cur = self._conn.execute(
            "INSERT INTO session(persona_id, created_at, updated_at) VALUES(?,?,?)",
            (persona_id, now, now),
        )
        self._conn.commit()
        return cur.lastrowid

    def latest_session(self, persona_id: str) -> Optional[int]:
        """返回该 persona 最近一条有消息的 session id(用于重启后恢复上下文)。"""
        row = self._conn.execute(
            """SELECT s.id FROM session s JOIN message m ON m.session_id = s.id
               WHERE s.persona_id=? GROUP BY s.id ORDER BY MAX(m.id) DESC LIMIT 1""",
            (persona_id,),
        ).fetchone()
        return int(row["id"]) if row else None

    def touch_session(self, session_id: int) -> None:
        self._conn.execute(
            "UPDATE session SET updated_at=? WHERE id=?",
            (int(time.time()), session_id),
        )
        self._conn.commit()

    # ---- messages ----

    def add_message(
        self,
        session_id: int,
        role: str,
        content: str,
        *,
        tool_name: Optional[str] = None,
        tool_args: Optional[dict] = None,
    ) -> int:
        now = int(time.time())
        cur = self._conn.execute(
            """INSERT INTO message(session_id, role, content, tool_name, tool_args, created_at)
               VALUES(?,?,?,?,?,?)""",
            (
                session_id, role, content,
                tool_name,
                json.dumps(tool_args, ensure_ascii=False) if tool_args else None,
                now,
            ),
        )
        self.touch_session(session_id)
        return cur.lastrowid

    def recent_messages(
        self, session_id: int, limit: int = 50, role_filter: Optional[str] = None
    ) -> list[dict]:
        sql = "SELECT * FROM message WHERE session_id=?"
        params: list = [session_id]
        if role_filter:
            sql += " AND role=?"
            params.append(role_filter)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        rows = self._conn.execute(sql, params).fetchall()
        # 翻正序
        rows = list(reversed(rows))
        out = []
        for r in rows:
            d = dict(r)
            if d.get("tool_args"):
                try:
                    d["tool_args"] = json.loads(d["tool_args"])
                except Exception:
                    pass
            out.append(d)
        return out

    # ---- summary ----

    def get_summary(self, persona_id: str) -> Optional[str]:
        row = self._conn.execute(
            "SELECT summary FROM summary WHERE persona_id=?", (persona_id,)
        ).fetchone()
        return row["summary"] if row else None

    def set_summary(self, persona_id: str, text: str) -> None:
        now = int(time.time())
        self._conn.execute(
            """INSERT INTO summary(persona_id, summary, updated_at) VALUES(?,?,?)
               ON CONFLICT(persona_id) DO UPDATE SET summary=excluded.summary, updated_at=excluded.updated_at""",
            (persona_id, text, now),
        )
        self._conn.commit()

    # ---- close ----

    def close(self) -> None:
        self._conn.close()
