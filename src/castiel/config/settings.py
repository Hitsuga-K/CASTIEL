import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from castiel.config.paths import (
    LLAMA_SERVER_FILE,
    MEMORY_DB_FILE,
    MODEL_FILE,
    PROJECT_ROOT,
    PACKAGED,
    SETTINGS_FILE,
    is_within_project,
)
from castiel.llm.models import DEFAULT_MODEL_ID


@dataclass
class AppSettings:
    model_id: str = DEFAULT_MODEL_ID
    model_path: str = str(MODEL_FILE.relative_to(PROJECT_ROOT))
    server_path: str = "tools/llama.cpp/llama-server.exe"
    database_path: str = str(MEMORY_DB_FILE.relative_to(PROJECT_ROOT))
    context_tokens: int = 4096
    generation_tokens: int = 384
    cpu_threads: int = 2
    avatar_size: int = 160
    avatar_opacity: float = 1.0
    avatar_walking: bool = True
    avatar_window_interactions: bool = True
    ui_animations: bool = True
    avatar_x: int | None = None
    avatar_y: int | None = None


class SettingsStore:
    def __init__(self, path: Path = SETTINGS_FILE) -> None:
        self.path = path
        self._settings = AppSettings()
        self.load()

    @property
    def value(self) -> AppSettings:
        return self._settings

    def load(self) -> AppSettings:
        if not self.path.exists():
            return self._settings
        if not is_within_project(self.path):
            raise ValueError("Файл настроек должен находиться внутри папки CASTIEL.")

        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Не удалось прочитать настройки: {exc}") from exc

        if not isinstance(data, dict):
            raise ValueError("Файл настроек должен содержать JSON-объект.")
        allowed = set(AppSettings.__dataclass_fields__)
        clean = {key: value for key, value in data.items() if key in allowed}
        self._settings = AppSettings(**{**asdict(self._settings), **clean})
        return self._settings

    def update(self, **changes: Any) -> AppSettings:
        allowed = set(AppSettings.__dataclass_fields__)
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"Неизвестные параметры: {', '.join(sorted(unknown))}")

        values = asdict(self._settings)
        values.update(changes)
        self._settings = AppSettings(**values)
        self.save()
        return self._settings

    def resolve_project_path(self, configured_path: str) -> Path:
        path = Path(configured_path)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        path = path.resolve()
        if not is_within_project(path):
            raise ValueError("Модель, сервер и база данных должны располагаться внутри папки CASTIEL.")
        return path

    def resolve_server_path(self) -> Path:
        # The installed executable is immutable application content; a writable
        # settings file cannot redirect execution to an arbitrary binary.
        if PACKAGED:
            return LLAMA_SERVER_FILE
        return self.resolve_project_path(self.value.server_path)

    def save(self) -> None:
        if not is_within_project(self.path):
            raise ValueError("Файл настроек должен находиться внутри папки CASTIEL.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(asdict(self._settings), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
