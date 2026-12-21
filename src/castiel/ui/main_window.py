import html
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from castiel.core.chat_service import ChatService
from castiel.config.paths import PROJECT_ROOT, is_within_project
from castiel.knowledge.dialog import KnowledgeDialog
from castiel.knowledge.store import ALLOWED_EXTENSIONS, MAX_FILE_BYTES, KnowledgeStore
from castiel.llm.models import ModelOption
from castiel.memory.store import MemoryStore
from castiel.ui.memory_dialog import MemoryDialog
from castiel.ui.model_dialog import ModelSelectionDialog
from castiel.ui.workers import ChatWorker


class ChatWindow(QMainWindow):
    thinking_changed = Signal(bool)
    model_selection_changed = Signal(object)

    def __init__(
        self,
        service: ChatService,
        memory: MemoryStore,
        knowledge: KnowledgeStore,
    ) -> None:
        super().__init__()
        self.service = service
        self.memory = memory
        self.knowledge = knowledge
        self._worker: ChatWorker | None = None
        self._allow_close = False
        self._sleeping = False
        self._selected_file: tuple[str, str] | None = None

        self.setWindowTitle("CASTIEL — разговор")
        self.resize(760, 620)

        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(False)
        self.transcript.setObjectName("transcript")
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Напишите Кастиэлю…")
        self.input.setMaximumHeight(120)
        self.file_label = QLabel("Файл не выбран")
        self.file_label.setToolTip("Файл будет использован только в следующем сообщении.")
        self.attach_file_button = QPushButton("Выбрать файл…")
        self.clear_file_button = QPushButton("Убрать")
        self.attach_file_button.clicked.connect(self.select_file)
        self.clear_file_button.clicked.connect(self.clear_selected_file)

        attachment_row = QHBoxLayout()
        attachment_row.addWidget(self.file_label, 1)
        attachment_row.addWidget(self.attach_file_button)
        attachment_row.addWidget(self.clear_file_button)

        self.status = QLabel(f"Модель: {self.service.llm.model.name}")
        self.model_button = QPushButton("Модель…")
        self.model_button.setToolTip(self.service.llm.model.description)
        self.model_button.clicked.connect(self.choose_model)
        self.send_button = QPushButton("Отправить")
        self.memory_button = QPushButton("Память")
        self.knowledge_button = QPushButton("Архив")
        self.send_button.clicked.connect(self.send_message)
        self.memory_button.clicked.connect(self.open_memory_dialog)
        self.knowledge_button.clicked.connect(self.open_knowledge_dialog)

        buttons = QHBoxLayout()
        buttons.addWidget(self.status, 1)
        buttons.addWidget(self.model_button)
        buttons.addWidget(self.memory_button)
        buttons.addWidget(self.knowledge_button)
        buttons.addWidget(self.send_button)

        layout = QVBoxLayout()
        layout.addWidget(self.transcript, 1)
        layout.addLayout(attachment_row)
        layout.addWidget(self.input)
        layout.addLayout(buttons)

        container = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background: #10151b; color: #e8edf2; }
            QTextBrowser, QPlainTextEdit { background: #18212b; border: 1px solid #344454; border-radius: 6px; padding: 8px; }
            QPushButton { background: #29445a; border: 0; border-radius: 5px; padding: 8px 14px; }
            QPushButton:hover { background: #37617e; }
            QLabel { color: #aebdca; }
            """
        )
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.send_message)
        self._load_history()

    def _load_history(self) -> None:
        for message in self.memory.recent_chat(limit=100):
            self._append_message(message["role"], message["content"])

    def _append_message(self, role: str, content: str) -> None:
        label = "Вы" if role == "user" else "Кастиэль"
        color = "#8fc7e8" if role == "user" else "#e6c982"
        safe = html.escape(content).replace("\n", "<br>")
        self.transcript.append(f'<p><b style="color:{color}">{label}:</b><br>{safe}</p>')
        self.transcript.verticalScrollBar().setValue(
            self.transcript.verticalScrollBar().maximum()
        )

    def submit_text(self, text: str) -> None:
        if text.strip():
            self.input.setPlainText(text)
            self.send_message()

    @property
    def is_busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def set_sleeping(self, sleeping: bool) -> None:
        self._sleeping = bool(sleeping)
        self.input.setEnabled(not self._sleeping)
        self.send_button.setEnabled(not self._sleeping)
        self.attach_file_button.setEnabled(not self._sleeping)
        if self._sleeping:
            self.status.setText("Кастиэль отдыхает. Разбудите его через меню.")
        else:
            self.status.setText(f"Модель: {self.service.llm.model.name}")

    def choose_model(self) -> None:
        if self.is_busy:
            QMessageBox.information(
                self,
                "Модель CASTIEL",
                "Дождитесь ответа Кастиэля, прежде чем менять модель.",
            )
            return

        dialog = ModelSelectionDialog(self.service.llm.model.id, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            selected = self.service.llm.select_model(dialog.model_id)
        except ValueError as exc:
            QMessageBox.warning(self, "Модель CASTIEL", str(exc))
            return

        self.update_model_selection(selected)

    def update_model_selection(self, model: ModelOption) -> None:
        self.status.setText(f"Модель: {model.name}")
        self.model_button.setToolTip(model.description)
        self.model_selection_changed.emit(model)

    def select_file(self) -> None:
        filters = " ".join(f"*{extension}" for extension in sorted(ALLOWED_EXTENSIONS))
        selected, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Выберите текстовый файл внутри D:\\CASTIEL",
            str(PROJECT_ROOT),
            f"Текст и исходный код ({filters});;Все файлы (*.*)",
        )
        if not selected:
            return
        try:
            resolved = Path(selected).resolve(strict=True)
            if not is_within_project(resolved):
                raise ValueError("Для режима наблюдателя можно выбрать файл только внутри D:\\CASTIEL.")
            if resolved.suffix.casefold() not in ALLOWED_EXTENSIONS:
                raise ValueError("Этот тип файла не поддерживается для текстового анализа.")
            if resolved.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("Файл больше 1 МБ; выберите файл поменьше.")
            content = resolved.read_text(encoding="utf-8-sig", errors="replace")
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, "Не удалось прочитать файл", str(exc))
            return
        if "\x00" in content:
            QMessageBox.warning(
                self,
                "Не удалось прочитать файл",
                "Выберите текстовый файл, а не бинарный.",
            )
            return

        relative = resolved.relative_to(PROJECT_ROOT).as_posix()
        self._selected_file = (relative, content[:5_000])
        self.file_label.setText(f"Файл: {relative}")
        self.file_label.setToolTip(
            "Файл используется только в следующем сообщении; "
            "в долговременную память его содержимое не сохраняется."
        )

    def clear_selected_file(self) -> None:
        self._selected_file = None
        self.file_label.setText("Файл не выбран")
        self.file_label.setToolTip("Файл будет использован только в следующем сообщении.")

    def send_message(self) -> None:
        if self._sleeping:
            self.status.setText("Кастиэль отдыхает. Разбудите его через меню.")
            return
        if self._worker is not None and self._worker.isRunning():
            self.status.setText("Я ещё отвечаю.")
            return
        message = self.input.toPlainText().strip()
        selected_file = self._selected_file
        if not message and selected_file is None:
            return
        if not message and selected_file is not None:
            message = f"Проанализируй выбранный файл {Path(selected_file[0]).name}."

        self.input.clear()
        display_message = message
        if selected_file is not None:
            display_message += f"\n[Файл: {selected_file[0]}]"
        self._append_message("user", display_message)
        self.clear_selected_file()
        self.status.setText("Думаю…")
        self.send_button.setEnabled(False)
        self.model_button.setEnabled(False)
        self.thinking_changed.emit(True)

        self._worker = ChatWorker(self.service, message, selected_file)
        self._worker.completed.connect(self._on_response)
        self._worker.failed.connect(self._on_error)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    def _on_response(self, response: str) -> None:
        self._append_message("assistant", response)
        self.status.setText("Готов.")
        self.thinking_changed.emit(False)

    def _on_error(self, message: str) -> None:
        self._append_message("assistant", message)
        self.status.setText("Нужна проверка модели или локального сервера.")
        self.thinking_changed.emit(False)

    def _on_worker_finished(self) -> None:
        self.send_button.setEnabled(True)
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self.model_button.setEnabled(True)

    def open_memory_dialog(self) -> None:
        dialog = MemoryDialog(self.memory, self)
        dialog.exec()

    def open_knowledge_dialog(self) -> None:
        dialog = KnowledgeDialog(self.knowledge, self)
        dialog.exec()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt event naming
        if self._allow_close:
            event.accept()
        else:
            self.hide()
            event.ignore()

    def shutdown_window(self) -> None:
        self._allow_close = True
        self.close()

    def wait_for_worker(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.wait()
