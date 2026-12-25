"""Resumable, opt-in downloads of pinned Hugging Face GGUF artifacts.

No network request is made by status(), select_model() or local_path().
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import threading
import time
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from castiel.config.paths import MODEL_FILE, PROJECT_ROOT
from castiel.llm.models import DEFAULT_MODEL_ID, ModelOption

CHUNK_BYTES = 1024 * 1024
DISK_MARGIN = 64 * 1024 * 1024


class ModelDownloadError(RuntimeError):
    pass


class DownloadCancelled(ModelDownloadError):
    pass


def _trusted_url(url: str) -> bool:
    parts = urlparse(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and not parts.username and not parts.password and (
        host == "huggingface.co" or host.endswith(".huggingface.co") or
        host == "hf.co" or host.endswith(".hf.co")
    )


class _HuggingFaceRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _trusted_url(newurl):
            raise ModelDownloadError("Сервер предложил небезопасный адрес загрузки.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(request):
    if not _trusted_url(request.full_url):
        raise ModelDownloadError("Разрешены только HTTPS-ссылки каталога Hugging Face.")
    return build_opener(_HuggingFaceRedirect()).open(request, timeout=15)


def human_bytes(value: int) -> str:
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.2f} ГБ"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f} МБ"
    if value >= 1_000:
        return f"{value / 1_000:.1f} КБ"
    return f"{value} Б"


def physical_ram_gib() -> float | None:
    try:
        if os.name == "nt":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong) for name in
                    ("total", "available", "page_total", "page_available", "virtual_total",
                     "virtual_available", "extended_available")
                ]

            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status.total / 1024**3
        else:
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1024**3
    except (OSError, ValueError, AttributeError):
        pass
    return None


@dataclass(frozen=True)
class DownloadStatus:
    state: str
    completed: int
    total: int


@dataclass(frozen=True)
class DownloadProgress:
    completed: int
    total: int
    speed: float
    phase: str


class ModelDownloads:
    """A read-only catalog until download() is explicitly called."""

    def __init__(self, models_root: Path = PROJECT_ROOT / "models",
                 default_path: Path = MODEL_FILE, opener=None):
        self.root = Path(models_root).resolve()
        self.default_path = Path(default_path).absolute()
        self._opener = opener or _open
        self._busy = threading.Lock()
        self._verified = {}
        # A caller may use a configured legacy default file elsewhere inside its
        # own workspace, but never outside the parent of the model storage root.
        if self.root.parent not in self.default_path.resolve().parents:
            raise ValueError("Модель должна располагаться внутри рабочей папки CASTIEL.")

    def _checked_path(self, path: Path, root: Path) -> Path:
        candidate = path.resolve()
        if root not in candidate.parents or path.is_symlink():
            raise ModelDownloadError("Небезопасный путь к файлу модели.")
        return candidate

    def files(self, option: ModelOption):
        if not option.available or not option.id or option.id != Path(option.id).name:
            raise ModelDownloadError("Модель недоступна в проверенном каталоге.")
        result = []
        for artifact in option.artifacts:
            if artifact.filename != Path(artifact.filename).name or not artifact.filename.endswith(".gguf"):
                raise ModelDownloadError("Неверное имя файла GGUF.")
            if option.id == DEFAULT_MODEL_ID:
                target = self._checked_path(self.default_path, self.root.parent)
            else:
                target = self._checked_path(self.root / option.id / artifact.filename, self.root)
            result.append((artifact, target))
        return result

    @staticmethod
    def _looks_complete(target: Path, size: int) -> bool:
        try:
            if not target.is_file() or target.stat().st_size != size:
                return False
            with target.open("rb") as stream:
                return stream.read(4) == b"GGUF"
        except OSError:
            return False

    def _partial(self, target: Path) -> Path:
        path = target.with_name(target.name + ".part")
        return self._checked_path(path, self.root.parent)

    def status(self, option: ModelOption) -> DownloadStatus:
        if not option.available:
            return DownloadStatus("unavailable", 0, 0)
        completed = 0
        all_ready = True
        conflict = False
        for artifact, target in self.files(option):
            if self._looks_complete(target, artifact.size):
                completed += artifact.size
                continue
            all_ready = False
            if target.exists():
                conflict = True
            partial = self._partial(target)
            try:
                if partial.is_file():
                    completed += min(artifact.size, partial.stat().st_size)
            except OSError:
                pass
        state = ("installed" if all_ready else "conflict" if conflict else
                 "partial" if completed else "missing")
        return DownloadStatus(state, completed, option.size_bytes)

    def free_bytes(self) -> int:
        root = self.root
        while not root.exists() and root != root.parent:
            root = root.parent
        return shutil.disk_usage(root).free

    def _verify(self, path, artifact, cancel=None, progress=None):
        stat = path.stat()
        key = (stat.st_size, stat.st_mtime_ns, artifact.sha256)
        if self._verified.get(path) == key:
            return True
        # Files installed by the verified downloader get a lightweight receipt.
        # Full hashing is still required if size/date/digest metadata changes.
        receipt = self._checked_path(path.with_name(path.name + ".verified.json"), self.root.parent)
        try:
            if json.loads(receipt.read_text("utf-8")) == list(key):
                self._verified[path] = key
                return True
        except (OSError, ValueError):
            pass
        if stat.st_size != artifact.size:
            return False
        digest = hashlib.sha256()
        completed = 0
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(CHUNK_BYTES), b""):
                if cancel and cancel.is_set():
                    raise DownloadCancelled("Загрузка отменена; проверка будет повторена.")
                digest.update(chunk)
                completed += len(chunk)
                if progress:
                    progress(completed)
        if digest.hexdigest() != artifact.sha256:
            return False
        self._verified[path] = key
        try:
            receipt.write_text(json.dumps(list(key)), "utf-8")
        except OSError:
            pass  # The verified file remains usable without the receipt.
        return True

    def local_path(self, option: ModelOption, *, verify=False) -> Path:
        status = self.status(option)
        if status.state != "installed":
            raise ModelDownloadError("Модель не скачана. Откройте вкладку «Модель» и нажмите «Скачать».")
        files = self.files(option)
        if verify:
            for artifact, path in files:
                if not self._verify(path, artifact):
                    raise ModelDownloadError(
                        f"Контрольная сумма {path.name} не совпадает. "
                        "Исходный файл сохранён; переместите его из папки моделей и скачайте заново."
                    )
        # llama.cpp automatically discovers the other numbered GGUF shards.
        return files[0][1]

    def _download_file(self, option, artifact, target, cancel, progress, offset):
        partial = self._partial(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if self._looks_complete(target, artifact.size) and self._verify(
                target, artifact, cancel, lambda n: progress(offset + artifact.size, 0, "Проверка")
            ):
                return
            raise ModelDownloadError(f"Файл {target.name} уже существует, но не соответствует каталогу. "
                                     "Он сохранён; переместите его из папки моделей для повторной загрузки.")
        start = partial.stat().st_size if partial.exists() else 0
        if start > artifact.size:
            partial.unlink()
            start = 0
        remaining = artifact.size - start
        if self.free_bytes() < remaining + DISK_MARGIN:
            raise ModelDownloadError("Недостаточно места на диске для завершения загрузки.")
        if remaining:
            headers = {"User-Agent": "CASTIEL/0.1 model-downloader", "Accept-Encoding": "identity"}
            if start:
                headers["Range"] = f"bytes={start}-"
            req = Request(option.download_url(artifact), headers=headers)
            with self._opener(req) as response:
                status = response.status
                if status == 206:
                    expected = f"bytes {start}-{artifact.size - 1}/{artifact.size}"
                    if response.headers.get("Content-Range") != expected:
                        raise ModelDownloadError("Сервер вернул неверный диапазон файла.")
                elif status == 200:
                    start = 0  # Range ignored; restart the owned partial, never final file.
                else:
                    raise ModelDownloadError(f"Ошибка HTTP {status}.")
                remaining = artifact.size - start
                if self.free_bytes() + (partial.stat().st_size if start == 0 and partial.exists() else 0) < remaining + DISK_MARGIN:
                    raise ModelDownloadError("Недостаточно свободного места для загрузки.")
                content_length = response.headers.get("Content-Length")
                if content_length is not None and int(content_length) != remaining:
                    raise ModelDownloadError("Размер ответа не совпадает с метаданными каталога.")
                if response.headers.get("Content-Encoding", "identity") != "identity":
                    raise ModelDownloadError("Сервер вернул неподдерживаемое кодирование файла.")
                begin = time.monotonic()
                count = start
                with partial.open("ab" if start else "wb") as stream:
                    while True:
                        if cancel.is_set():
                            raise DownloadCancelled("Загрузка отменена. Скачанная часть сохранена.")
                        chunk = response.read(CHUNK_BYTES)
                        if not chunk:
                            break
                        if count + len(chunk) > artifact.size:
                            raise ModelDownloadError("Получено больше байтов, чем ожидалось.")
                        stream.write(chunk)
                        count += len(chunk)
                        speed = (count - start) / max(time.monotonic() - begin, 0.1)
                        progress(offset + count, speed, "Загрузка")
                if count != artifact.size:
                    raise ModelDownloadError("Загрузка прервалась. Скачанная часть сохранена.")
        if cancel.is_set():
            raise DownloadCancelled("Загрузка отменена. Скачанная часть сохранена.")
        # Verify directly (without receipt cache) before making a final file.
        digest = hashlib.sha256()
        completed = 0
        with partial.open("rb") as stream:
            magic = stream.read(4)
            stream.seek(0)
            for chunk in iter(lambda: stream.read(CHUNK_BYTES), b""):
                if cancel.is_set():
                    raise DownloadCancelled("Проверка отменена. Скачанная часть сохранена.")
                digest.update(chunk)
                completed += len(chunk)
                progress(offset + artifact.size, 0, "Проверка SHA-256")
        if completed != artifact.size or magic != b"GGUF" or digest.hexdigest() != artifact.sha256:
            partial.unlink()  # only this managed, invalid temporary download
            raise ModelDownloadError("Контрольная сумма не совпала. Повторите загрузку.")
        if target.exists():
            raise ModelDownloadError("Файл появился во время загрузки. Он не был перезаписан.")
        # Atomically publish without overwriting even if another process added a
        # final file between the preceding check and publication.
        try:
            if os.name == "nt":
                os.rename(partial, target)
            else:
                os.link(partial, target)
                partial.unlink()
        except FileExistsError as exc:
            raise ModelDownloadError("Файл появился во время загрузки. Он не был перезаписан.") from exc
        stat = target.stat()
        key = (stat.st_size, stat.st_mtime_ns, artifact.sha256)
        self._verified[target] = key
        receipt = self._checked_path(target.with_name(target.name + ".verified.json"), self.root.parent)
        try:
            receipt.write_text(json.dumps(list(key)), "utf-8")
        except OSError:
            pass

    def download(self, option: ModelOption, cancel: threading.Event,
                 callback=lambda _progress: None):
        if not self._busy.acquire(blocking=False):
            raise ModelDownloadError("Уже выполняется загрузка модели.")
        try:
            files = self.files(option)
            # Guard disk for all remaining shards, not just the first file.
            status = self.status(option)
            if status.state == "conflict":
                raise ModelDownloadError("В папке уже есть несовпадающий файл. Он не будет удалён.")
            if status.completed < option.size_bytes and self.free_bytes() < option.size_bytes - status.completed + DISK_MARGIN:
                raise ModelDownloadError("Недостаточно места на диске для всех файлов модели.")
            base = 0
            last_emit = 0.0

            def report(completed, speed, phase):
                nonlocal last_emit
                now = time.monotonic()
                if now - last_emit >= 0.15:
                    callback(DownloadProgress(completed, option.size_bytes, speed, phase))
                    last_emit = now

            for artifact, target in files:
                if cancel.is_set():
                    raise DownloadCancelled("Загрузка отменена. Скачанная часть сохранена.")
                self._download_file(option, artifact, target, cancel, report, base)
                base += artifact.size
            callback(DownloadProgress(base, option.size_bytes, 0, "Готово"))
            return self.local_path(option, verify=False)
        except (OSError, ValueError) as exc:
            raise ModelDownloadError(f"Не удалось скачать модель: {exc}") from exc
        finally:
            self._busy.release()
