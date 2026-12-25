import json
import os
import socket
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from castiel.config.paths import LOG_DIR, PACKAGED, PROJECT_ROOT
from castiel.config.external import external_popen
from castiel.config.settings import AppSettings, SettingsStore
from castiel.llm.model_downloads import ModelDownloadError, ModelDownloads
from castiel.llm.models import ModelOption, get_model_option


def conservative_token_count(messages: list[dict[str, str]]) -> int:
    """Byte-level upper estimate plus role/template overhead for older servers."""
    return 64 + sum(
        24 + len(message["role"].encode("utf-8")) + len(message["content"].encode("utf-8"))
        for message in messages
    )


class ModelUnavailableError(RuntimeError):
    pass


class LlamaCppClient:
    """Starts the project-local llama.cpp server and talks to its loopback API."""

    def __init__(self, settings: AppSettings, settings_store: SettingsStore) -> None:
        self._settings = settings
        self._settings_store = settings_store
        self._process: subprocess.Popen[bytes] | None = None
        self._base_url: str | None = None
        self._log_handle = None
        self._tokenizer_available: bool | None = None
        self._template_available: bool | None = None
        self.using_byte_estimate = False

    @property
    def model_downloads(self) -> ModelDownloads:
        if not hasattr(self, '_model_downloads'):
            self._model_downloads = ModelDownloads(
                default_path=self._settings_store.resolve_project_path(self._settings.model_path))
        return self._model_downloads

    @property
    def model(self) -> ModelOption:
        return get_model_option(self._settings.model_id)

    @property
    def context_window(self) -> int:
        return max(1024, min(int(self._settings.context_tokens), 8192))

    @property
    def generation_limit(self) -> int:
        return min(max(64, min(int(self._settings.generation_tokens), 1024)),
                   self.context_window // 2)

    def select_model(self, model_id: str) -> ModelOption:
        selected = get_model_option(model_id)
        try:
            self.model_downloads.local_path(selected)
        except ModelDownloadError as exc:
            raise ModelUnavailableError(str(exc)) from exc
        if selected.id == self._settings.model_id:
            return selected
        self.shutdown()
        self._settings = self._settings_store.update(model_id=selected.id)
        return selected

    def _get_executable_and_model(self) -> tuple[Path, ModelOption, Path]:
        executable = self._settings_store.resolve_server_path()
        if not executable.is_file():
            raise ModelUnavailableError("Не найден llama-server.exe. " + (
                "Повторите установку CASTIEL_Setup.exe." if PACKAGED else
                "Разместите CPU-сборку в tools/llama.cpp/."))
        option = self.model
        try:
            model_path = self.model_downloads.local_path(option, verify=True)
        except (ModelDownloadError, OSError) as exc:
            raise ModelUnavailableError(str(exc)) from exc
        return executable, option, model_path

    @staticmethod
    def _free_local_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def _start_server(self) -> str:
        if self._process and self._process.poll() is None and self._base_url:
            return self._base_url

        executable, model, model_path = self._get_executable_and_model()
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self._log_handle = (LOG_DIR / "llama-server.log").open("ab")
        port = self._free_local_port()
        command = [str(executable), "--model", str(model_path)]
        command.extend([
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--ctx-size",
            str(self.context_window),
            "--parallel",
            "1",
            "--no-context-shift",
            "--threads",
            str(max(1, min(self._settings.cpu_threads, 4))),
            "--jinja",
        ])
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        child_env = None
        if PACKAGED:
            cache = PROJECT_ROOT / "models" / "cache"
            cache.mkdir(parents=True, exist_ok=True)
            child_env = {**os.environ, "LLAMA_CACHE": str(cache)}
        try:
            self._process = external_popen(
                command,
                cwd=str(executable.parent),
                stdin=subprocess.DEVNULL,
                stdout=self._log_handle,
                stderr=subprocess.STDOUT,
                shell=False,
                close_fds=True,
                creationflags=creation_flags,
                env=child_env,
            )
        except OSError as exc:
            self._close_log()
            raise ModelUnavailableError(f"Не удалось запустить локальный сервер модели: {exc}") from exc

        self._base_url = f"http://127.0.0.1:{port}"
        startup_timeout = 300 if model.size_bytes > 5_000_000_000 else 90
        deadline = time.monotonic() + startup_timeout
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                self._close_log()
                raise ModelUnavailableError(
                    "llama-server завершился при запуске. Подробности находятся в data/logs/llama-server.log."
                )
            try:
                with urlopen(f"{self._base_url}/health", timeout=1) as response:
                    if response.status == 200:
                        return self._base_url
            except (OSError, URLError):
                time.sleep(0.5)

        self.shutdown()
        raise ModelUnavailableError(
            f"Модель не ответила за {startup_timeout} секунд. "
            "Загрузка модели в память может занять время. Журнал: data/logs/llama-server.log."
        )

    def _local_json(self, endpoint: str, payload: dict) -> dict:
        base_url = self._start_server()
        request = Request(
            f"{base_url}{endpoint}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
        if not isinstance(result, dict):
            raise ValueError("Некорректный ответ токенизатора.")
        return result

    def _tokenize(self, prompt: str) -> int:
        tokens = self._local_json("/tokenize", {
            "content": prompt, "add_special": True, "parse_special": True,
        })["tokens"]
        if not isinstance(tokens, list) or not tokens or not all(isinstance(t, int) for t in tokens):
            raise ValueError("Некорректный список токенов.")
        self._tokenizer_available = True
        return len(tokens)

    def count_tokens(self, messages: list[dict[str, str]]) -> int:
        """Prefer actual template; older servers can still tokenize raw chat data."""
        self._start_server()
        if self._tokenizer_available is False:
            self.using_byte_estimate = True
            return conservative_token_count(messages)

        template_prompt = None
        if self._template_available is not False:
            try:
                template_prompt = self._local_json("/apply-template", {
                    "messages": messages,
                    "chat_template_kwargs": {"enable_thinking": False},
                })["prompt"]
                if not isinstance(template_prompt, str) or not template_prompt:
                    raise ValueError("Некорректный шаблон чата.")
                self._template_available = True
            except HTTPError as exc:
                if exc.code in {404, 405, 501}:
                    self._template_available = False
                template_prompt = None
            except (OSError, URLError, TimeoutError, ValueError, KeyError, TypeError):
                template_prompt = None
        try:
            if template_prompt is not None:
                count = self._tokenize(template_prompt)
                self.using_byte_estimate = False
                return count
            # Old llama.cpp: tokenization is still available, but not the template.
            # JSON quotes/escaping and a generous per-role / fixed reserve make
            # this safer than dividing Russian text by an English character ratio.
            raw = json.dumps(messages, ensure_ascii=False)
            count = self._tokenize(raw) + 32 * len(messages) + 128
            self.using_byte_estimate = False
            return count
        except HTTPError as exc:
            if exc.code in {404, 405, 501}:
                self._tokenizer_available = False
        except (OSError, URLError, TimeoutError, ValueError, KeyError, TypeError):
            pass
        self.using_byte_estimate = True
        return conservative_token_count(messages)

    def chat(self, messages: list[dict[str, str]], *,
             max_tokens: int | None = None, temperature: float = 0.7) -> str:
        base_url = self._start_server()
        payload = {
            "messages": messages,
            "temperature": temperature,
            "top_p": 0.9,
            "max_tokens": self.generation_limit if max_tokens is None else max(1, min(int(max_tokens), self.context_window - 128)),
            "chat_template_kwargs": {"enable_thinking": False},
        }
        request = Request(
            f"{base_url}/v1/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=600) as response:
                body = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")[:500]
            raise ModelUnavailableError(f"Сервер модели вернул ошибку {exc.code}: {details}") from exc
        except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise ModelUnavailableError(f"Не удалось получить ответ от локальной модели: {exc}") from exc

        try:
            choice = body["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelUnavailableError("Локальная модель вернула ответ в неизвестном формате.") from exc
        if not isinstance(content, str):
            raise ModelUnavailableError("Локальная модель вернула пустой или неподдерживаемый ответ.")
        if max_tokens is not None and choice.get("finish_reason") == "length":
            raise ModelUnavailableError("Резюме достигло предела генерации и могло быть обрезано.")
        return content.strip()

    def _close_log(self) -> None:
        if self._log_handle:
            self._log_handle.close()
            self._log_handle = None

    def shutdown(self) -> None:
        process = self._process
        self._process = None
        self._base_url = None
        self._tokenizer_available = None
        self._template_available = None
        self.using_byte_estimate = False
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        self._close_log()
