import os
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from castiel.config.paths import PROJECT_ROOT, is_within_project


ALLOWED_EXTENSIONS = {
    ".cfg",
    ".csv",
    ".ini",
    ".json",
    ".md",
    ".py",
    ".rst",
    ".toml",
    ".txt",
    ".yaml",
    ".yml",
}
IGNORED_DIRECTORIES = {
    ".git",
    ".runtime",
    ".tmp",
    ".uv_cache",
    ".venv",
    "__pycache__",
    "build",
    "data",
    "dist",
    "models",
    "node_modules",
    "tools",
}
MAX_FILE_BYTES = 1_000_000
MAX_FILES_PER_IMPORT = 500
CHUNK_SIZE = 1_400
CHUNK_OVERLAP = 180


@dataclass(frozen=True)
class KnowledgeHit:
    source: str
    category: str
    content: str


@dataclass(frozen=True)
class KnowledgeLocationHit:
    name: str
    kind: str
    path: Path


@dataclass(frozen=True)
class ImportReport:
    indexed_files: int
    indexed_chunks: int
    skipped_files: int


class KnowledgeStore:
    """Indexes only text sources explicitly selected inside the project folder."""

    def __init__(self, path: Path) -> None:
        if not is_within_project(path):
            raise ValueError("Архив знаний должен находиться внутри папки CASTIEL.")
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
                CREATE TABLE IF NOT EXISTS knowledge_sources (
                    id INTEGER PRIMARY KEY,
                    relative_path TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL,
                    indexed_at TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    chunk_count INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_chunks (
                    id INTEGER PRIMARY KEY,
                    source_id INTEGER NOT NULL REFERENCES knowledge_sources(id) ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    search_text TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_source
                    ON knowledge_chunks(source_id, chunk_index);
                """
            )

    def index_path(self, selected_path: Path, category: str) -> ImportReport:
        if category not in {"project", "canon", "unverified"}:
            raise ValueError("Неизвестная категория источника.")
        try:
            selected = Path(selected_path).expanduser().resolve(strict=True)
        except OSError as exc:
            raise ValueError(f"Не удалось открыть выбранный источник: {exc}") from exc
        if not is_within_project(selected):
            raise ValueError("Можно добавлять источники только из папки CASTIEL.")

        skipped = 0
        if selected.is_file():
            candidates = [selected]
        elif selected.is_dir():
            candidates = list(self._iter_files(selected))
        else:
            raise ValueError("Выбранный путь не является файлом или папкой.")

        if len(candidates) > MAX_FILES_PER_IMPORT:
            skipped += len(candidates) - MAX_FILES_PER_IMPORT
            candidates = candidates[:MAX_FILES_PER_IMPORT]

        indexed_files = 0
        indexed_chunks = 0
        for file_path in candidates:
            if not self._is_supported(file_path):
                skipped += 1
                continue
            try:
                size_bytes = file_path.stat().st_size
                if size_bytes > MAX_FILE_BYTES:
                    skipped += 1
                    continue
                content = file_path.read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                skipped += 1
                continue
            if "\x00" in content:
                skipped += 1
                continue

            chunks = self._split_text(content)
            if not chunks:
                skipped += 1
                continue
            self._store_file(file_path, category, size_bytes, chunks)
            indexed_files += 1
            indexed_chunks += len(chunks)

        return ImportReport(indexed_files, indexed_chunks, skipped)

    @staticmethod
    def _iter_files(directory: Path):
        for root, dirs, names in os.walk(directory, followlinks=False):
            root_path = Path(root)
            dirs[:] = sorted(
                name
                for name in dirs
                if name.casefold() not in IGNORED_DIRECTORIES
                and not name.startswith(".")
                and not (root_path / name).is_symlink()
            )
            for name in sorted(names):
                path = root_path / name
                if (
                    path.suffix.casefold() in ALLOWED_EXTENSIONS
                    and path.is_file()
                    and is_within_project(path)
                ):
                    yield path

    @staticmethod
    def _is_supported(path: Path) -> bool:
        return path.suffix.casefold() in ALLOWED_EXTENSIONS and is_within_project(path)

    @staticmethod
    def _split_text(text: str) -> list[str]:
        text = text.strip()
        if not text:
            return []
        chunks: list[str] = []
        start = 0
        while start < len(text):
            end = min(start + CHUNK_SIZE, len(text))
            if end < len(text):
                boundary = text.rfind("\n", start + CHUNK_SIZE // 2, end)
                if boundary > start:
                    end = boundary
            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            if end >= len(text):
                break
            start = max(start + 1, end - CHUNK_OVERLAP)
        return chunks

    def _store_file(
        self,
        file_path: Path,
        category: str,
        size_bytes: int,
        chunks: list[str],
    ) -> None:
        relative_path = file_path.relative_to(PROJECT_ROOT).as_posix()
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT id FROM knowledge_sources WHERE relative_path = ?",
                (relative_path,),
            ).fetchone()
            if row:
                source_id = int(row["id"])
                self._connection.execute(
                    "UPDATE knowledge_sources SET category = ?, indexed_at = ?, size_bytes = ?, chunk_count = ? WHERE id = ?",
                    (category, timestamp, size_bytes, len(chunks), source_id),
                )
                self._connection.execute(
                    "DELETE FROM knowledge_chunks WHERE source_id = ?",
                    (source_id,),
                )
            else:
                cursor = self._connection.execute(
                    "INSERT INTO knowledge_sources(relative_path, category, indexed_at, size_bytes, chunk_count) VALUES (?, ?, ?, ?, ?)",
                    (relative_path, category, timestamp, size_bytes, len(chunks)),
                )
                source_id = int(cursor.lastrowid)

            self._connection.executemany(
                "INSERT INTO knowledge_chunks(source_id, chunk_index, content, search_text) VALUES (?, ?, ?, ?)",
                [
                    (source_id, index, chunk, chunk.casefold())
                    for index, chunk in enumerate(chunks)
                ],
            )

    def list_sources(self) -> list[dict[str, str | int]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT relative_path, category, indexed_at, size_bytes, chunk_count FROM knowledge_sources ORDER BY relative_path COLLATE NOCASE"
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_source(self, relative_path: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM knowledge_sources WHERE relative_path = ?",
                (relative_path,),
            )

    def search(self, query: str, limit: int = 3) -> list[KnowledgeHit]:
        terms = list(
            dict.fromkeys(
                re.findall(r"[^\W_]{2,}", query.casefold(), flags=re.UNICODE)
            )
        )[:8]
        if not terms:
            return []
        with self._lock:
            rows = self._connection.execute(
                "SELECT s.relative_path, s.category, c.content, c.search_text "
                "FROM knowledge_chunks c JOIN knowledge_sources s ON s.id = c.source_id"
            ).fetchall()

        ranked: list[tuple[int, KnowledgeHit]] = []
        for row in rows:
            search_text = row["search_text"]
            path_text = row["relative_path"].casefold()
            score = sum(min(search_text.count(term), 5) for term in terms)
            score += sum(2 for term in terms if term in path_text)
            if score:
                ranked.append(
                    (
                        score,
                        KnowledgeHit(
                            source=row["relative_path"],
                            category=row["category"],
                            content=row["content"],
                        ),
                    )
                )
        ranked.sort(key=lambda item: (-item[0], item[1].source.casefold()))

        selected: list[KnowledgeHit] = []
        per_source: dict[str, int] = {}
        for _score, hit in ranked:
            count = per_source.get(hit.source, 0)
            if count >= 2:
                continue
            selected.append(hit)
            per_source[hit.source] = count + 1
            if len(selected) >= max(1, min(int(limit), 5)):
                break
        return selected

    def search_locations(self, query: str, limit: int = 8) -> list[KnowledgeLocationHit]:
        terms = list(
            dict.fromkeys(
                re.findall(r"[^\W_]{2,}", query.casefold(), flags=re.UNICODE)
            )
        )[:8]
        if not terms:
            return []

        entries = self._openable_entries()
        ranked: list[tuple[int, KnowledgeLocationHit]] = []
        for entry in entries:
            searchable = entry.name.casefold()
            if entry.name == f"{PROJECT_ROOT.name}/":
                searchable += " " + PROJECT_ROOT.name.casefold()
            score = sum(1 for term in terms if term in searchable)
            if score:
                ranked.append((score, entry))
        ranked.sort(key=lambda item: (-item[0], item[1].name.casefold()))
        return [entry for _score, entry in ranked[: max(1, min(int(limit), 12))]]

    def open_location(self, requested_name: str) -> str:
        requested = requested_name.replace("\\", "/").strip().strip("/").casefold()
        if not requested:
            return "Путь не указан. Ничего не открыто."
        location = next(
            (
                entry
                for entry in self._openable_entries()
                if entry.name.replace("\\", "/").strip().strip("/").casefold()
                == requested
            ),
            None,
        )
        if location is None:
            return "Этот путь не найден среди выбранных источников архива. Ничего не открыто."
        if not location.path.exists() or not is_within_project(location.path):
            return "Выбранный источник больше недоступен или находится вне папки CASTIEL."
        if os.name != "nt":
            return "Открытие файлов и папок доступно только в Windows."
        try:
            os.startfile(str(location.path))  # type: ignore[attr-defined]
        except OSError as exc:
            return f"Не удалось открыть «{location.name}»: {exc}"
        return f"Открываю {location.kind}: «{location.name}»."

    def _openable_entries(self) -> list[KnowledgeLocationHit]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT DISTINCT relative_path FROM knowledge_sources"
            ).fetchall()

        entries: dict[str, KnowledgeLocationHit] = {}
        for row in rows:
            source_path = (PROJECT_ROOT / row["relative_path"]).resolve()
            if not source_path.is_file() or not is_within_project(source_path):
                continue
            relative_file = source_path.relative_to(PROJECT_ROOT).as_posix()
            entries[relative_file.casefold()] = KnowledgeLocationHit(
                name=relative_file,
                kind="файл",
                path=source_path,
            )

            parent = source_path.parent
            while is_within_project(parent):
                relative_dir = parent.relative_to(PROJECT_ROOT).as_posix()
                display_name = (
                    f"{PROJECT_ROOT.name}/" if relative_dir == "." else f"{relative_dir}/"
                )
                entries[display_name.casefold()] = KnowledgeLocationHit(
                    name=display_name,
                    kind="папку",
                    path=parent,
                )
                if parent == PROJECT_ROOT:
                    break
                parent = parent.parent
        return list(entries.values())

    def close(self) -> None:
        with self._lock:
            self._connection.close()
