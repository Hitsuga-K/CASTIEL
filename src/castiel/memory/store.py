import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from castiel.config.paths import MEMORY_DB_FILE, is_within_project


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class ChatSummary:
    through_id: int = 0
    content: str = ""


class MemoryStore:
    """SQLite storage for chat history, user-approved memories, and action logs."""

    def __init__(self, path: Path = MEMORY_DB_FILE) -> None:
        if not is_within_project(path):
            raise ValueError("База данных должна находиться внутри папки CASTIEL.")
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._initialize()

    def _initialize(self) -> None:
        with self._lock, self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS chat_history (
                    id INTEGER PRIMARY KEY,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chat_history_created
                    ON chat_history(created_at, id);

                CREATE TABLE IF NOT EXISTS chat_summary (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    through_id INTEGER NOT NULL REFERENCES chat_history(id) ON DELETE CASCADE,
                    content TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS action_log (
                    id INTEGER PRIMARY KEY,
                    action TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def add_chat(self, role: str, content: str) -> int:
        if role not in {"user", "assistant"}:
            raise ValueError("Неизвестная роль сообщения.")
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "INSERT INTO chat_history(role, content, created_at) VALUES (?, ?, ?)",
                (role, content, _now()),
            )
            return int(cursor.lastrowid)

    def chat_summary(self) -> ChatSummary:
        with self._lock:
            row = self._connection.execute(
                "SELECT through_id, content FROM chat_summary WHERE singleton = 1"
            ).fetchone()
        return ChatSummary(int(row["through_id"]), row["content"]) if row else ChatSummary()

    def chat_rows_after(self, through_id: int, last_id: int, limit: int = 65) -> list[dict]:
        """Read a bounded chronological page of uncompacted messages."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT id, role, content FROM chat_history "
                "WHERE id > ? AND id <= ? ORDER BY id LIMIT ?",
                (through_id, last_id, max(1, min(int(limit), 256))),
            ).fetchall()
        return [dict(row) for row in rows]

    def chat_message(self, message_id: int) -> dict:
        with self._lock:
            row = self._connection.execute(
                "SELECT id, role, content FROM chat_history WHERE id = ?", (message_id,)
            ).fetchone()
        if row is None:
            raise ValueError("Сообщение чата больше недоступно.")
        return dict(row)

    def save_chat_summary(self, summary: ChatSummary, expected: ChatSummary) -> None:
        """Commit coverage atomically; the complete transcript remains unchanged."""
        if (summary.through_id < expected.through_id or summary.through_id <= 0
                or not summary.content.strip()):
            raise ValueError("Некорректная граница резюме чата.")
        with self._lock, self._connection:
            if self.chat_summary() != expected:
                raise RuntimeError("Резюме чата изменилось во время суммаризации.")
            self._connection.execute(
                "INSERT INTO chat_summary(singleton, through_id, content, updated_at) VALUES (1, ?, ?, ?) "
                "ON CONFLICT(singleton) DO UPDATE SET through_id = excluded.through_id, "
                "content = excluded.content, updated_at = excluded.updated_at",
                (summary.through_id, summary.content, _now()),
            )

    def clear_chat(self) -> None:
        """Explicit deletion only; never used by automatic compaction."""
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM chat_summary")
            self._connection.execute("DELETE FROM chat_history")

    def recent_chat(self, limit: int = 12) -> list[dict[str, str]]:
        limit = max(1, min(int(limit), 100))
        with self._lock:
            rows = self._connection.execute(
                "SELECT role, content FROM chat_history ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]

    def list_memories(self) -> list[dict[str, str | int]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT id, content, created_at, updated_at FROM memories ORDER BY updated_at DESC, id DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def add_memory(self, content: str) -> int:
        content = content.strip()
        if not content:
            raise ValueError("Воспоминание не может быть пустым.")
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "INSERT INTO memories(content, created_at, updated_at) VALUES (?, ?, ?)",
                (content, _now(), _now()),
            )
        return int(cursor.lastrowid)

    def update_memory(self, memory_id: int, content: str) -> None:
        content = content.strip()
        if not content:
            raise ValueError("Воспоминание не может быть пустым.")
        with self._lock, self._connection:
            self._connection.execute(
                "UPDATE memories SET content = ?, updated_at = ? WHERE id = ?",
                (content, _now(), int(memory_id)),
            )

    def delete_memory(self, memory_id: int) -> None:
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM memories WHERE id = ?", (int(memory_id),))

    def search_memories(self, query: str, limit: int = 5) -> list[str]:
        terms = list(dict.fromkeys(re.findall(r"[^\W_]{3,}", query.casefold(), flags=re.UNICODE)))
        if not terms:
            return []
        terms = terms[:8]
        clauses = " OR ".join("content LIKE ? ESCAPE '\\'" for _ in terms)
        parameters = []
        for term in terms:
            escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            parameters.append(f"%{escaped}%")
        parameters.append(max(1, min(int(limit), 10)))
        with self._lock:
            rows = self._connection.execute(
                f"SELECT content FROM memories WHERE {clauses} ORDER BY updated_at DESC, id DESC LIMIT ?",
                parameters,
            ).fetchall()
        return [row["content"] for row in rows]

    def log_action(self, action: str, detail: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO action_log(action, detail, created_at) VALUES (?, ?, ?)",
                (action, detail, _now()),
            )

    def close(self) -> None:
        with self._lock:
            self._connection.close()
