from castiel.config.external import external_startfile
import ctypes
import difflib
import os
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from castiel.config.paths import PROJECT_ROOT
from castiel.tools.files import explicit_file_paths, explicit_paths, open_explicit_file, open_explicit_path
from castiel.tools.intents import is_open_file_request
from castiel.tools.registry import AppRegistry


Kind = Literal["app", "file", "folder"]
_DRIVE_PATH = re.compile(r"(?i)[a-z]:[\\/]")
_OPEN_COMMAND = re.compile(
    r"^(?:открой(?:те)?|открыть|открывай(?:те)?|запусти(?:те)?|запустить|open|launch)\s+(?P<target>.+)$",
    re.IGNORECASE,
)
_FOLDER_HINT = re.compile(r"^(?:папку|папка|каталог|директорию|folder|directory)\s+", re.IGNORECASE)
_FILE_HINT = re.compile(
    r"^(?:файл|документ|фото|фотографию|изображение|картинку|таблицу|file|document)\s+",
    re.IGNORECASE,
)
_APP_HINT = re.compile(r"^(?:программу|приложение|app|program)\s+", re.IGNORECASE)
_SKIP_DIRS = {
    "$recycle.bin",
    "appdata",
    "application data",
    "cache",
    "caches",
    "$windows.~bt",
    "node_modules",
    "program files",
    "program files (x86)",
    "system volume information",
    "temp",
    "tmp",
    "windows",
    "__pycache__",
    ".git",
    ".venv",
    ".uv_cache",
    ".runtime",
    ".tmp",
    "build",
    "dist",
    "models",
    "tools",
}
_SKIP_APP_NAMES = ("uninstall", "uninstaller", "update", "updater", "readme")
_EXECUTABLE_EXTENSIONS = {".appref-ms", ".bat", ".cmd", ".com", ".exe", ".lnk", ".msi", ".ps1", ".scr"}
_MAX_SEARCH_DEPTH = 4
_MAX_SEARCH_ENTRIES = 40_000
_APP_CACHE_SECONDS = 60.0
_TRANSLITERATION = str.maketrans(
    {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
        "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
        "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
        "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
        "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    }
)
_COMMON_APP_ALIASES = {
    "chrome": ("хром", "гугл хром"),
    "firefox": ("файрфокс", "фаерфокс", "мозилла"),
    "microsoft edge": ("эдж", "майкрософт эдж"),
    "visual studio code": ("vs code", "vscode", "вс код"),
    "pycharm": ("пичарм", "пайчарм"),
    "rider": ("райдер",),
    "telegram": ("телеграм", "телеграмм"),
    "discord": ("дискорд",),
    "steam": ("стим",),
    "notepad": ("блокнот",),
    "calculator": ("калькулятор",),
    "file explorer": ("проводник",),
    "task manager": ("диспетчер задач",),
    "microsoft store": ("магазин майкрософт",),
}
_GENERIC_MEMORY_WORDS = {
    "открой", "откройте", "открыть", "открывай", "запусти", "запустить", "путь", "файл",
    "файла", "файлу", "документ", "приложение", "программу", "команда", "означает", "открывать",
}
_KNOWN_FOLDER_ALIASES = {
    "рабочий стол": ("desktop", "рабочий стол"),
    "документы": ("documents", "документы"),
    "загрузки": ("downloads", "загрузки"),
    "изображения": ("pictures", "изображения", "фотографии", "фото"),
    "фотографии": ("pictures", "изображения", "фотографии", "фото"),
    "музыка": ("music", "музыка"),
    "видео": ("videos", "видео"),
}


@dataclass(frozen=True)
class OpenCandidate:
    name: str
    path: Path | str
    kind: Kind
    aliases: tuple[str, ...] = ()
    registry_name: str | None = None
    score: float = 0.0


class ComputerActionRouter:
    """Resolve direct app/file/folder requests before asking the chat model."""

    def __init__(self, apps: AppRegistry) -> None:
        self.apps = apps
        self.pending_choices: list[OpenCandidate] = []
        self._app_cache: list[OpenCandidate] = []
        self._app_cache_at = 0.0

    def handle_open(self, message: str, memories: list[str] | None = None) -> str | None:
        memories = memories or []
        if self.pending_choices:
            selection = self._pending_selection(message)
            if selection == "cancel":
                self.pending_choices.clear()
                return "Хорошо, ничего не открываю."
            if isinstance(selection, OpenCandidate):
                self.pending_choices.clear()
                return self._open(selection)
            self.pending_choices.clear()

        request = self._parse_open_request(message)
        if request is None:
            return None
        target, mode = request

        if _DRIVE_PATH.search(target):
            paths = explicit_paths([message])
            if not paths:
                return "Не нашёл этот путь. Проверь его и повтори команду."
            matches = [
                OpenCandidate(
                    name=path.name if path.is_file() else str(path),
                    path=path,
                    kind="file" if path.is_file() else "folder",
                )
                for path in paths
            ]
            if len(matches) == 1:
                return self._open(matches[0])
            self.pending_choices = matches[:3]
            return self._choices_message(target, self.pending_choices)

        special = self._special_location(target)
        if special is not None and mode in {"auto", "folder"}:
            return self._open(special)

        if mode in {"auto", "app"}:
            app_result = self._choose_or_open(self._rank(self._applications(), target), target)
            if app_result is not None:
                return app_result
            if mode == "app":
                return f"Не нашёл приложение «{target}» среди разрешённых программ и ярлыков Windows."

        if mode in {"auto", "file"}:
            remembered = self._remembered_files(target, memories)
            file_result = self._choose_or_open(remembered, target)
            if file_result is not None:
                return file_result

        if mode in {"auto", "file", "folder"}:
            found = self._search_user_paths(target, mode)
            search_result = self._choose_or_open(found, target)
            if search_result is not None:
                return search_result

        return None

    @staticmethod
    def _parse_open_request(message: str) -> tuple[str, Literal["auto", "app", "file", "folder"]] | None:
        if not is_open_file_request(message):
            return None
        text = message.strip().casefold().replace("ё", "е")
        text = re.sub(r"^(?:кастиэль|кастиль|castiel|капри)\s*[,.:;-]?\s*", "", text)
        text = re.sub(r"^(?:пожалуйста|мне)\s+", "", text)
        match = _OPEN_COMMAND.match(text)
        if not match:
            return None
        target = match.group("target").strip().rstrip(" .,;!?")
        mode: Literal["auto", "app", "file", "folder"] = "auto"
        for pattern, selected_mode in (
            (_FOLDER_HINT, "folder"),
            (_FILE_HINT, "file"),
            (_APP_HINT, "app"),
        ):
            hint = pattern.match(target)
            if hint:
                hinted_target = target[hint.end() :].strip()
                if hinted_target:
                    target = hinted_target
                    mode = selected_mode  # type: ignore[assignment]
                break
        target = re.sub(r"^(?:мне|пожалуйста)\s+", "", target, flags=re.IGNORECASE)
        target = re.sub(r"\s+пожалуйста$", "", target, flags=re.IGNORECASE).strip(" ,.;:!?\"'«»")
        return (target, mode) if target else None

    def _applications(self) -> list[OpenCandidate]:
        configured: list[OpenCandidate] = []
        configured_labels: set[str] = set()
        try:
            for app in self.apps.apps():
                configured_labels.update(
                    _normalize(label)
                    for label in (app.name, *app.aliases, *_common_aliases(app.name))
                    if _normalize(label)
                )
                configured.append(
                    OpenCandidate(
                        name=app.name,
                        path=app.path,
                        kind="app",
                        aliases=app.aliases + _common_aliases(app.name),
                        registry_name=app.name,
                    )
                )
        except ValueError:
            pass

        now = time.monotonic()
        if now - self._app_cache_at >= _APP_CACHE_SECONDS:
            discovered: list[OpenCandidate] = []
            seen_paths: set[str] = set()
            seen_labels: set[str] = set()
            scanned = 0
            for root in _app_search_roots():
                if not root.is_dir():
                    continue
                for current, dirs, filenames in os.walk(root, topdown=True, followlinks=False):
                    current_path = Path(current)
                    depth = len(current_path.relative_to(root).parts)
                    if depth >= 8:
                        dirs[:] = []
                    else:
                        dirs[:] = [
                            name
                            for name in dirs
                            if not name.startswith(".")
                            and name.casefold() not in _SKIP_DIRS
                            and not (current_path / name).is_symlink()
                        ]
                    for filename in filenames:
                        scanned += 1
                        if scanned > 12_000:
                            break
                        shortcut = current_path / filename
                        if shortcut.suffix.casefold() not in {".lnk", ".appref-ms"}:
                            continue
                        name = shortcut.stem.strip()
                        normalized = _normalize(name)
                        aliases = _common_aliases(name)
                        labels = {normalized, *(_normalize(alias) for alias in aliases)}
                        if (
                            not normalized
                            or labels.intersection(configured_labels)
                            or labels.intersection(seen_labels)
                            or any(word in normalized for word in _SKIP_APP_NAMES)
                        ):
                            continue
                        key = os.path.normcase(str(shortcut))
                        if key in seen_paths or not shortcut.is_file():
                            continue
                        seen_paths.add(key)
                        discovered.append(
                            OpenCandidate(
                                name=name,
                                path=shortcut,
                                kind="app",
                                aliases=aliases,
                            )
                        )
                        seen_labels.update(labels)
                    if scanned > 12_000:
                        break
                if scanned > 12_000:
                    break
            self._app_cache = discovered
            self._app_cache_at = now
        return configured + self._app_cache

    def _remembered_files(self, target: str, memories: list[str]) -> list[OpenCandidate]:
        candidates: list[OpenCandidate] = []
        for memory in memories:
            paths = explicit_file_paths([memory])
            if not paths:
                continue
            terms = {
                word
                for word in _normalize(target).split()
                if len(word) >= 3 and word not in _GENERIC_MEMORY_WORDS
            }
            memory_text = _normalize(memory)
            for path in paths:
                if terms and not any(term in memory_text or term in _normalize(path.stem) for term in terms):
                    continue
                candidates.append(
                    OpenCandidate(
                        name=path.name,
                        path=path,
                        kind="app" if path.suffix.casefold() in {".exe", ".lnk", ".appref-ms"} else "file",
                        aliases=(path.stem,),
                    )
                )
        return self._rank(candidates, target)

    def _search_user_paths(self, target: str, mode: str) -> list[OpenCandidate]:
        matches: list[OpenCandidate] = []
        examined = 0
        for root in _search_roots():
            if not root.is_dir():
                continue
            try:
                resolved_root = root.resolve()
            except OSError:
                continue
            for current, dirs, filenames in os.walk(resolved_root, topdown=True, followlinks=False):
                current_path = Path(current)
                try:
                    depth = len(current_path.relative_to(resolved_root).parts)
                except ValueError:
                    dirs[:] = []
                    continue
                if depth >= _MAX_SEARCH_DEPTH:
                    dirs[:] = []
                else:
                    dirs[:] = [
                        name
                        for name in dirs
                        if not name.startswith(".")
                        and name.casefold() not in _SKIP_DIRS
                        and not (current_path / name).is_symlink()
                    ]

                if mode in {"auto", "folder"}:
                    for dirname in dirs:
                        examined += 1
                        if examined > _MAX_SEARCH_ENTRIES:
                            break
                        folder = current_path / dirname
                        matches.append(OpenCandidate(dirname, folder, "folder"))

                if mode in {"auto", "file"}:
                    for filename in filenames:
                        examined += 1
                        if examined > _MAX_SEARCH_ENTRIES:
                            break
                        path = current_path / filename
                        if not path.is_file():
                            continue
                        if mode == "auto" and path.suffix.casefold() in _EXECUTABLE_EXTENSIONS:
                            continue
                        matches.append(OpenCandidate(path.name, path, "file", aliases=(path.stem,)))
                if examined > _MAX_SEARCH_ENTRIES:
                    break
            if examined > _MAX_SEARCH_ENTRIES:
                break
        return self._rank(matches, target)

    def _rank(self, candidates: list[OpenCandidate], target: str) -> list[OpenCandidate]:
        ranked: dict[str, OpenCandidate] = {}
        for candidate in candidates:
            names = (candidate.name, *candidate.aliases)
            score = max((_similarity(target, name) for name in names), default=0.0)
            if score < 0.62:
                continue
            key = os.path.normcase(str(candidate.path))
            previous = ranked.get(key)
            if previous is None or score > previous.score:
                ranked[key] = OpenCandidate(
                    candidate.name,
                    candidate.path,
                    candidate.kind,
                    candidate.aliases,
                    candidate.registry_name,
                    score,
                )
        return sorted(ranked.values(), key=lambda item: (-item.score, item.name.casefold()))

    def _choose_or_open(self, matches: list[OpenCandidate], target: str) -> str | None:
        if not matches:
            return None
        top = matches[0]
        second = matches[1] if len(matches) > 1 else None
        if top.score >= 0.84 and (second is None or top.score - second.score >= 0.12):
            self.pending_choices.clear()
            return self._open(top)
        if top.score >= 0.70:
            close = [item for item in matches if top.score - item.score < 0.12][:3]
            if len(close) == 1 and top.score >= 0.82:
                self.pending_choices.clear()
                return self._open(top)
            if len(close) == 1:
                return None
            self.pending_choices = close
            return self._choices_message(target, close)
        return None

    def _choices_message(self, target: str, choices: list[OpenCandidate]) -> str:
        options = "\n".join(
            f"{index}. {self._kind_label(item.kind)} «{item.name}»"
            for index, item in enumerate(choices, start=1)
        )
        return f"Нашёл несколько подходящих вариантов для «{target}»:\n{options}\nСкажи номер или точное имя."

    def _pending_selection(self, message: str) -> OpenCandidate | str | None:
        normalized = _normalize(message)
        if normalized in {"отмена", "не надо", "стоп", "нет", "cancel"}:
            return "cancel"
        numbers = {
            "1": 0, "первый": 0, "первая": 0, "первое": 0, "номер один": 0,
            "2": 1, "второй": 1, "вторая": 1, "второе": 1, "номер два": 1,
            "3": 2, "третий": 2, "третья": 2, "третье": 2, "номер три": 2,
        }
        index = numbers.get(normalized)
        if index is not None and index < len(self.pending_choices):
            return self.pending_choices[index]
        for candidate in self.pending_choices:
            if normalized == _normalize(candidate.name):
                return candidate
        return None

    @staticmethod
    def _kind_label(kind: Kind) -> str:
        return {"app": "приложение", "file": "файл", "folder": "папка"}[kind]

    def _open(self, candidate: OpenCandidate) -> str:
        if candidate.registry_name:
            return self.apps.launch(candidate.registry_name)
        path = candidate.path
        try:
            if isinstance(path, str) and path.startswith("shell:"):
                if os.name != "nt":
                    return "Эта папка Windows доступна только в Windows."
                external_startfile(path)
            elif isinstance(path, Path):
                resolved = path.resolve(strict=True)
                if not resolved.exists():
                    return f"«{candidate.name}» больше не найдено."
                if candidate.kind == "app" and resolved.suffix.casefold() in {".exe", ".lnk", ".appref-ms"}:
                    external_startfile(str(resolved))
                elif candidate.kind == "file":
                    return open_explicit_file(str(resolved), [resolved])
                else:
                    return open_explicit_path(str(resolved), [resolved])
            else:
                return "Не удалось определить путь. Ничего не открыто."
        except (OSError, RuntimeError) as exc:
            return f"Не удалось открыть «{candidate.name}»: {exc}"
        return f"Открываю {self._kind_label(candidate.kind)} «{candidate.name}»."

    def _special_location(self, target: str) -> OpenCandidate | None:
        query = _normalize(target)
        drive = re.fullmatch(r"(?:диск|раздел|drive)\s+([a-zа-я])", query)
        if drive:
            letter = {"ц": "c", "д": "d", "с": "c"}.get(drive.group(1), drive.group(1))
            path = Path(f"{letter.upper()}:\\")
            if path.exists():
                return OpenCandidate(f"диск {letter.upper()}", path, "folder", score=1.0)

        if query in {"этот компьютер", "мой компьютер", "this pc", "my computer"}:
            return OpenCandidate("Этот компьютер", "shell:MyComputerFolder", "folder", score=1.0)
        if query in {"корзина", "recycle bin"}:
            return OpenCandidate("Корзина", "shell:RecycleBinFolder", "folder", score=1.0)

        roots = _known_folders()
        for russian, (english, *aliases) in _KNOWN_FOLDER_ALIASES.items():
            if query not in {russian, *aliases}:
                continue
            path = roots.get(english)
            if path and path.is_dir():
                return OpenCandidate(russian.title(), path, "folder", aliases=tuple(aliases), score=1.0)
        return None


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value.casefold().replace("ё", "е"))
    return " ".join(re.sub(r"[^\w]+", " ", value, flags=re.UNICODE).split())


def _transliterate(value: str) -> str:
    return _normalize(value).translate(_TRANSLITERATION)


def _similarity(query: str, candidate: str) -> float:
    query_variants = {_normalize(query), _transliterate(query)}
    candidate_variants = {_normalize(candidate), _transliterate(candidate)}
    best = 0.0
    for left in query_variants:
        if not left:
            continue
        left_words = set(left.split())
        for right in candidate_variants:
            if not right:
                continue
            right_words = set(right.split())
            if left == right:
                return 1.0
            if left_words and left_words.issubset(right_words):
                best = max(best, 0.94)
            if left in right:
                best = max(best, 0.84 + 0.12 * len(left) / len(right))
            if right in left:
                best = max(best, 0.78 + 0.08 * len(right) / len(left))
            best = max(best, difflib.SequenceMatcher(None, left, right).ratio())
    return best


def _common_aliases(name: str) -> tuple[str, ...]:
    normalized = _normalize(name)
    aliases = []
    for key, values in _COMMON_APP_ALIASES.items():
        if key in normalized:
            aliases.extend(values)
    return tuple(dict.fromkeys(aliases))


def _shell_folder(csidl: int) -> Path | None:
    if os.name != "nt":
        return None
    try:
        get_folder = ctypes.windll.shell32.SHGetFolderPathW
        get_folder.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.POINTER(ctypes.c_wchar),
        ]
        get_folder.restype = ctypes.c_long
        buffer = ctypes.create_unicode_buffer(32_768)
        if get_folder(None, csidl, None, 0, buffer) == 0 and buffer.value:
            return Path(buffer.value)
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    return None


def _known_folders() -> dict[str, Path]:
    home = Path.home()
    values = {
        "desktop": (_shell_folder(0x10), home / "Desktop"),
        "documents": (_shell_folder(0x05), home / "Documents"),
        "pictures": (_shell_folder(0x27), home / "Pictures"),
        "music": (_shell_folder(0x0D), home / "Music"),
        "videos": (_shell_folder(0x0E), home / "Videos"),
        "downloads": (None, home / "Downloads"),
    }
    result: dict[str, Path] = {}
    for name, options in values.items():
        path = next((option for option in options if option and option.is_dir()), None)
        if path is not None:
            result[name] = path
    for variable in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        onedrive = os.environ.get(variable)
        if onedrive:
            base = Path(onedrive)
            for name in values:
                candidate = base / {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads",
                                    "pictures": "Pictures", "music": "Music", "videos": "Videos"}[name]
                if name not in result and candidate.is_dir():
                    result[name] = candidate
    return result


def _app_search_roots() -> list[Path]:
    roots = [
        _shell_folder(0x02),  # per-user Start Menu\Programs
        _shell_folder(0x17),  # common Start Menu\Programs
        _shell_folder(0x10),  # per-user desktop
        _shell_folder(0x19),  # common desktop
    ]
    home = Path.home()
    roots.extend((home / "OneDrive" / "Desktop", home / "Desktop"))
    return _dedupe_roots(path for path in roots if path is not None)


def _search_roots() -> list[Path]:
    roots = [Path.home(), PROJECT_ROOT]
    known = _known_folders()
    home = Path.home().resolve()
    roots.extend(
        path
        for path in known.values()
        if not (path.resolve() == home or home in path.resolve().parents)
    )
    return _dedupe_roots(roots)


def _dedupe_roots(paths) -> list[Path]:
    roots: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        key = os.path.normcase(str(resolved))
        if key not in seen and resolved.is_dir():
            seen.add(key)
            roots.append(resolved)
    return roots
