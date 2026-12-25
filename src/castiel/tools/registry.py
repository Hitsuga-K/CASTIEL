from castiel.config.external import external_startfile, external_popen
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from castiel.config.paths import ALLOWED_APPS_FILE, is_within_project


@dataclass(frozen=True)
class AllowedApp:
    name: str
    path: Path
    aliases: tuple[str, ...]
    arguments: tuple[str, ...]


class AppRegistry:
    """Loads only explicit user-approved apps; model output never supplies a path or arguments."""

    def __init__(self, registry_file: Path = ALLOWED_APPS_FILE) -> None:
        self.registry_file = registry_file

    def apps(self) -> list[AllowedApp]:
        data = self._read_data()

        result: list[AllowedApp] = []
        for entry in data.get("apps", []):
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            path = entry.get("path")
            aliases = entry.get("aliases", [])
            arguments = entry.get("arguments", [])
            if not isinstance(name, str) or not name.strip():
                continue
            if not isinstance(path, str) or not Path(path).is_absolute():
                continue
            if Path(path).suffix.casefold() not in {".exe", ".lnk"}:
                continue
            if not isinstance(aliases, list) or not all(isinstance(item, str) for item in aliases):
                continue
            if not isinstance(arguments, list) or not all(isinstance(item, str) for item in arguments):
                continue
            result.append(
                AllowedApp(
                    name=name.strip(),
                    path=Path(path),
                    aliases=tuple(aliases),
                    arguments=tuple(arguments),
                )
            )
        return result

    def add_app(self, name: str, path: Path, aliases: tuple[str, ...] = ()) -> None:
        name = name.strip()
        try:
            resolved = Path(path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"Не удалось проверить выбранное приложение: {exc}") from exc
        if not name:
            raise ValueError("Укажите отображаемое имя приложения.")
        if resolved.suffix.casefold() not in {".exe", ".lnk"} or not resolved.is_file():
            raise ValueError("Выберите существующий файл .exe или ярлык .lnk.")
        data = self._read_data()
        normalized_name = " ".join(name.casefold().split())
        normalized_path = str(resolved).casefold()
        for entry in data["apps"]:
            if not isinstance(entry, dict):
                continue
            old_name = entry.get("name")
            old_path = entry.get("path")
            if isinstance(old_name, str) and " ".join(old_name.casefold().split()) == normalized_name:
                raise ValueError(f"Имя «{name}» уже занято в списке.")
            if isinstance(old_path, str) and old_path.casefold() == normalized_path:
                raise ValueError("Этот файл уже есть в списке разрешённых приложений.")

        clean_aliases = list(dict.fromkeys(alias.strip() for alias in aliases if alias.strip()))
        data["apps"].append(
            {
                "name": name,
                "path": str(resolved),
                "aliases": clean_aliases,
                "arguments": [],
            }
        )
        self._write_data(data)

    def remove_app(self, name: str) -> None:
        data = self._read_data()
        normalized = " ".join(name.casefold().split())
        data["apps"] = [
            entry
            for entry in data["apps"]
            if not (
                isinstance(entry, dict)
                and isinstance(entry.get("name"), str)
                and " ".join(entry["name"].casefold().split()) == normalized
            )
        ]
        self._write_data(data)

    def _read_data(self) -> dict:
        if not self.registry_file.exists():
            return {"apps": []}
        try:
            data = json.loads(self.registry_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Не удалось прочитать список разрешённых приложений: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("apps"), list):
            raise ValueError("Список приложений должен содержать JSON-массив apps.")
        return data

    def _write_data(self, data: dict) -> None:
        if not is_within_project(self.registry_file):
            raise ValueError("Список приложений должен находиться внутри папки CASTIEL.")
        self.registry_file.parent.mkdir(parents=True, exist_ok=True)
        self.registry_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def names(self) -> list[str]:
        return [app.name for app in self.apps()]

    def find(self, requested_name: str) -> AllowedApp | None:
        key = " ".join(requested_name.casefold().split())
        matches = []
        for app in self.apps():
            candidates = (app.name, *app.aliases)
            if any(" ".join(candidate.casefold().split()) == key for candidate in candidates):
                matches.append(app)
        if len(matches) != 1:
            return None
        return matches[0]

    def launch(self, requested_name: str) -> str:
        app = self.find(requested_name)
        if app is None:
            return f"«{requested_name}» не найдено в списке разрешённых приложений. Запуск не выполнен."
        if not app.path.is_file():
            return f"Файл приложения «{app.name}» недоступен. Запуск не выполнен."

        try:
            if app.path.suffix.casefold() == ".lnk":
                if os.name != "nt":
                    return "Ярлыки Windows можно открыть только в Windows."
                external_startfile(str(app.path))
            else:
                external_popen(
                    [str(app.path), *app.arguments],
                    cwd=str(app.path.parent),
                    shell=False,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        except OSError as exc:
            return f"Не удалось открыть «{app.name}»: {exc}"
        return f"Открываю «{app.name}»."
