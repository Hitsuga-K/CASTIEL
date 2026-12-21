import json
import os
import socket
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from castiel.config.paths import LOG_DIR
from castiel.config.settings import AppSettings, SettingsStore
from castiel.llm.models import ModelOption, get_model_option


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

    @property
    def model(self) -> ModelOption:
        return get_model_option(self._settings.model_id)

    def select_model(self, model_id: str) -> ModelOption:
        selected = get_model_option(model_id)
        if selected.id == self._settings.model_id:
            return selected
        self.shutdown()
        self._settings = self._settings_store.update(model_id=selected.id)
        return selected

    def _get_executable_and_model(self) -> tuple[Path, ModelOption, Path | None]:
        executable = self._settings_store.resolve_project_path(self._settings.server_path)
        if not executable.is_file():
            raise ModelUnavailableError(
                "Не найден llama-server.exe. Разместите CPU-сборку в tools/llama.cpp/."
            )
        option = self.model
        model_path = None
        if option.hf_repo is None:
            model_path = self._settings_store.resolve_project_path(self._settings.model_path)
            if not model_path.is_file():
                raise ModelUnavailableError(
                    "Не найдена модель Qwen3-0.6B. Ожидается файл models/qwen3-0.6b-q4_k_m.gguf."
                )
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
        command = [
            str(executable),
        ]
        if model.hf_repo:
            command.extend(["--hf-repo", model.hf_repo])
        elif model_path is not None:
            command.extend(["--model", str(model_path)])
        command.extend([
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--ctx-size",
            str(max(1024, min(self._settings.context_tokens, 8192))),
            "--threads",
            str(max(1, min(self._settings.cpu_threads, 4))),
            "--jinja",
        ])
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._process = subprocess.Popen(
                command,
                cwd=str(executable.parent),
                stdin=subprocess.DEVNULL,
                stdout=self._log_handle,
                stderr=subprocess.STDOUT,
                shell=False,
                close_fds=True,
                creationflags=creation_flags,
            )
        except OSError as exc:
            self._close_log()
            raise ModelUnavailableError(f"Не удалось запустить локальный сервер модели: {exc}") from exc

        self._base_url = f"http://127.0.0.1:{port}"
        startup_timeout = 1800 if model.hf_repo else 90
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
            "Первое скачивание может занять время. Журнал: data/logs/llama-server.log."
        )

    def chat(self, messages: list[dict[str, str]]) -> str:
        base_url = self._start_server()
        payload = {
            "messages": messages,
            "temperature": 0.7,
            "top_p": 0.9,
            "max_tokens": max(64, min(self._settings.generation_tokens, 1024)),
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
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelUnavailableError("Локальная модель вернула ответ в неизвестном формате.") from exc
        if not isinstance(content, str):
            raise ModelUnavailableError("Локальная модель вернула пустой или неподдерживаемый ответ.")
        return content.strip()

    def _close_log(self) -> None:
        if self._log_handle:
            self._log_handle.close()
            self._log_handle = None

    def shutdown(self) -> None:
        process = self._process
        self._process = None
        self._base_url = None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        self._close_log()
