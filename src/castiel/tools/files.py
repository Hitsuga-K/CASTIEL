from castiel.config.external import external_startfile
import os
import re
from collections.abc import Iterable, Iterator
from pathlib import Path


_DRIVE_PATH_START = re.compile(r"(?i)[a-z]:[\\/]")
_TRAILING_PUNCTUATION = " \t.,;:!?)]}»”’'\""
_MAX_PATH_PREFIXES = 64


def explicit_paths(texts: Iterable[str], *, files_only: bool = False) -> list[Path]:
    """Return existing absolute paths literally present in user text or memory."""
    paths: dict[str, Path] = {}
    for text in texts:
        for line in text.splitlines():
            matches = list(_DRIVE_PATH_START.finditer(line))
            for index, match in enumerate(matches):
                end = matches[index + 1].start() if index + 1 < len(matches) else len(line)
                fragment = line[match.start() : end]
                for candidate in _path_prefixes(fragment):
                    try:
                        resolved = Path(candidate).expanduser().resolve(strict=True)
                    except (OSError, RuntimeError, ValueError):
                        continue
                    if resolved.exists() and (not files_only or resolved.is_file()):
                        paths.setdefault(os.path.normcase(str(resolved)), resolved)
                        break
    return list(paths.values())


def explicit_file_paths(texts: Iterable[str]) -> list[Path]:
    return explicit_paths(texts, files_only=True)


def _path_prefixes(fragment: str) -> Iterator[str]:
    candidate = fragment.strip()
    for _ in range(_MAX_PATH_PREFIXES):
        cleaned = candidate.rstrip(_TRAILING_PUNCTUATION)
        cleaned = cleaned.strip("\"'([{<")
        if cleaned:
            yield cleaned
        if not candidate or not candidate.rstrip().rsplit(None, 1):
            return
        parts = candidate.rstrip().rsplit(None, 1)
        if len(parts) != 2:
            return
        candidate = parts[0]


def open_explicit_file(requested_path: str, permitted_paths: Iterable[Path]) -> str:
    """Open a file named in the current request or a user-saved memory."""
    return _open_explicit_path(requested_path, permitted_paths, files_only=True)


def open_explicit_path(requested_path: str, permitted_paths: Iterable[Path]) -> str:
    """Open an existing file or folder explicitly named by the user."""
    return _open_explicit_path(requested_path, permitted_paths, files_only=False)


def _open_explicit_path(
    requested_path: str,
    permitted_paths: Iterable[Path],
    *,
    files_only: bool,
) -> str:
    try:
        resolved = Path(requested_path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return f"Путь «{requested_path}» не найден. Ничего не открыто."

    if not resolved.is_file() and (files_only or not resolved.is_dir()):
        return f"Путь «{requested_path}» не является файлом или папкой. Ничего не открыто."

    permitted = {os.path.normcase(str(path)) for path in permitted_paths}
    if os.path.normcase(str(resolved)) not in permitted:
        return "Открытие отменено: модель указала путь, которого нет в запросе или сохранённой памяти."

    if os.name != "nt":
        return "Открытие файлов через приложение Windows по умолчанию доступно только в Windows."
    try:
        external_startfile(str(resolved))
    except OSError as exc:
        return f"Не удалось открыть «{resolved}»: {exc}"
    return f"Открываю «{resolved.name}» в приложении по умолчанию."
