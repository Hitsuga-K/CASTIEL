"""Embedded CASTIEL pages; no application-level dialogs for page navigation."""
from pathlib import Path
import sqlite3

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from castiel.config.paths import PROJECT_ROOT, is_within_project
from castiel.knowledge.dialog import CATEGORY_LABELS
from castiel.knowledge.store import ALLOWED_EXTENSIONS, MAX_FILE_BYTES, ImportReport, KnowledgeStore
from castiel.llm.models import MODEL_OPTIONS, get_model_option
from castiel.memory.store import MemoryStore


def title(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("sectionTitle")
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def secondary(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("secondary")
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def page_layout(widget: QWidget, heading: str, subtitle: str) -> QVBoxLayout:
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(2, 4, 2, 2)
    layout.setSpacing(12)
    layout.addWidget(title(heading))
    layout.addWidget(secondary(subtitle))
    return layout


class MemoryPage(QWidget):
    def __init__(self, store: MemoryStore, parent=None):
        super().__init__(parent)
        self.store = store
        self.editing_id: int | None = None
        self.editing = False
        self.pending_delete: int | None = None
        layout = page_layout(self, "Память", "Дин • Только сведения, которые вы решили сохранить.")
        self.items = QListWidget()
        self.items.setWordWrap(True)
        self.items.itemDoubleClicked.connect(lambda _item: self.edit_selected())
        self.items.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.items, 1)
        self.add_button = QPushButton("Добавить")
        self.edit_button = QPushButton("Исправить")
        self.delete_button = QPushButton("Удалить")
        self.add_button.clicked.connect(self.add_memory)
        self.edit_button.clicked.connect(self.edit_selected)
        self.delete_button.clicked.connect(self.delete_selected)
        actions = QHBoxLayout()
        for button in (self.add_button, self.edit_button, self.delete_button):
            actions.addWidget(button)
        layout.addLayout(actions)

        self.editor_box = QWidget()
        editor_layout = QVBoxLayout(self.editor_box)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        self.editor_title = secondary("Новое воспоминание")
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("Что Кастиэль должен помнить?")
        self.editor.setFixedHeight(94)
        self.save_button = QPushButton("Сохранить")
        self.save_button.setProperty("primary", True)
        self.cancel_button = QPushButton("Отмена")
        self.save_button.clicked.connect(self.save_memory)
        self.cancel_button.clicked.connect(self.cancel_edit)
        row = QHBoxLayout()
        row.addWidget(self.save_button)
        row.addWidget(self.cancel_button)
        editor_layout.addWidget(self.editor_title)
        editor_layout.addWidget(self.editor)
        editor_layout.addLayout(row)
        layout.addWidget(self.editor_box)
        self.editor_box.hide()
        self.notice = secondary("Выберите запись или добавьте новую.")
        layout.addWidget(self.notice)
        self.refresh()

    def refresh(self):
        old = self.items.currentItem()
        selected_id = old.data(Qt.ItemDataRole.UserRole) if old else None
        self.items.clear()
        for memory in self.store.list_memories():
            item = QListWidgetItem(str(memory["content"]))
            item.setData(Qt.ItemDataRole.UserRole, int(memory["id"]))
            self.items.addItem(item)
            if int(memory["id"]) == selected_id:
                self.items.setCurrentItem(item)

    def _selection_changed(self):
        self.pending_delete = None
        self.delete_button.setText("Удалить")

    def _edit(self, memory_id: int | None, text: str):
        self.pending_delete = None
        self.delete_button.setText("Удалить")
        self.editing_id = memory_id
        self.editing = True
        self.editor_title.setText("Исправить воспоминание" if memory_id is not None else "Новое воспоминание")
        self.editor.setPlainText(text)
        self.editor_box.show()
        self.editor.setFocus()
        self.notice.setText("Запись сохраняется только после подтверждения.")

    def add_memory(self):
        if self.editing:
            self.notice.setText("Сначала сохраните или отмените текущее изменение.")
            self.editor.setFocus()
            return
        self._edit(None, "")

    def edit_selected(self):
        if self.editing:
            self.notice.setText("Сначала сохраните или отмените текущее изменение.")
            return
        item = self.items.currentItem()
        if item is not None:
            self._edit(int(item.data(Qt.ItemDataRole.UserRole)), item.text())
        else:
            self.notice.setText("Выберите воспоминание.")

    def save_memory(self):
        if not self.editing:
            return
        content = self.editor.toPlainText().strip()
        if not content:
            self.notice.setText("Воспоминание не может быть пустым.")
            return
        try:
            if self.editing_id is None:
                self.store.add_memory(content)
            else:
                self.store.update_memory(self.editing_id, content)
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            self.notice.setText(f"Не удалось сохранить: {exc}")
            return
        self.cancel_edit()
        self.refresh()
        self.notice.setText("Воспоминание сохранено.")

    def cancel_edit(self):
        self.editing = False
        self.editing_id = None
        self.editor.clear()
        self.editor_box.hide()
        self.notice.setText("Выберите запись или добавьте новую.")

    def delete_selected(self):
        if self.editing:
            self.notice.setText("Сначала сохраните или отмените текущее изменение.")
            return
        item = self.items.currentItem()
        if item is None:
            self.notice.setText("Выберите воспоминание для удаления.")
            return
        memory_id = int(item.data(Qt.ItemDataRole.UserRole))
        if self.pending_delete != memory_id:
            self.pending_delete = memory_id
            self.delete_button.setText("Подтвердить")
            self.notice.setText("Нажмите «Подтвердить» ещё раз, чтобы удалить именно эту запись.")
            return
        try:
            self.store.delete_memory(memory_id)
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            self.notice.setText(f"Не удалось удалить: {exc}")
            return
        self.pending_delete = None
        self.delete_button.setText("Удалить")
        self.refresh()
        self.notice.setText("Воспоминание удалено.")


class ArchiveIndexWorker(QThread):
    progress = Signal(int, int)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, store: KnowledgeStore, paths: list[Path], category: str, parent=None):
        super().__init__(parent)
        self.store, self.paths, self.category = store, paths, category

    def run(self):
        totals = ImportReport(0, 0, 0)
        try:
            for index, path in enumerate(self.paths, 1):
                report = self.store.index_path(path, self.category)
                totals = ImportReport(
                    totals.indexed_files + report.indexed_files,
                    totals.indexed_chunks + report.indexed_chunks,
                    totals.skipped_files + report.skipped_files,
                )
                self.progress.emit(index, len(self.paths))
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.completed.emit(totals)


class ArchivePage(QWidget):
    def __init__(self, store: KnowledgeStore, parent=None):
        super().__init__(parent)
        self.store = store
        self.worker: ArchiveIndexWorker | None = None
        self.pending_delete: str | None = None
        layout = page_layout(self, "Ангельский архив",
                             "Сэм • Добавляйте нужные текстовые источники из папки CASTIEL.")
        row = QHBoxLayout()
        row.addWidget(secondary("Тип источника"))
        self.category = QComboBox()
        for key, label in CATEGORY_LABELS.items():
            self.category.addItem(label, key)
        row.addWidget(self.category, 1)
        layout.addLayout(row)
        self.sources = QListWidget()
        self.sources.setWordWrap(True)
        self.sources.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.sources, 1)
        self.add_files_button = QPushButton("Добавить файлы")
        self.add_folder_button = QPushButton("Добавить папку")
        self.remove_button = QPushButton("Удалить")
        self.add_files_button.clicked.connect(self.add_files)
        self.add_folder_button.clicked.connect(self.add_folder)
        self.remove_button.clicked.connect(self.remove_selected)
        actions = QHBoxLayout()
        actions.addWidget(self.add_files_button)
        actions.addWidget(self.add_folder_button)
        actions.addWidget(self.remove_button)
        layout.addLayout(actions)
        self.notice = secondary("Индексация запускается только по вашему выбору. Исходные файлы не изменяются.")
        layout.addWidget(self.notice)
        self.refresh()

    @property
    def busy(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    def refresh(self):
        if self.busy:
            return
        old = self.sources.currentItem()
        selected = old.data(Qt.ItemDataRole.UserRole) if old else None
        self.sources.clear()
        for source in self.store.list_sources():
            category = CATEGORY_LABELS.get(str(source["category"]), "Источник")
            item = QListWidgetItem(
                f"{source['relative_path']}\n{category} · {source['chunk_count']} фрагм."
            )
            item.setData(Qt.ItemDataRole.UserRole, source["relative_path"])
            self.sources.addItem(item)
            if source["relative_path"] == selected:
                self.sources.setCurrentItem(item)

    def _selection_changed(self):
        self.pending_delete = None
        self.remove_button.setText("Удалить")

    def add_folder(self):
        if self.busy:
            return
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку CASTIEL", str(PROJECT_ROOT))
        if folder:
            self.index_paths([Path(folder)])

    def add_files(self):
        if self.busy:
            return
        filters = " ".join(f"*{extension}" for extension in sorted(ALLOWED_EXTENSIONS))
        files, _ = QFileDialog.getOpenFileNames(
            self, "Выберите файлы CASTIEL", str(PROJECT_ROOT),
            f"Текст и исходный код ({filters});;Все файлы (*.*)",
        )
        if files:
            self.index_paths([Path(file) for file in files])

    def index_paths(self, paths: list[Path]):
        if not paths or self.busy:
            return
        self.pending_delete = None
        self.remove_button.setText("Удалить")
        for control in (self.add_files_button, self.add_folder_button, self.remove_button, self.category):
            control.setEnabled(False)
        self.notice.setText("Индексация выбранных источников…")
        self.worker = ArchiveIndexWorker(self.store, paths, str(self.category.currentData()), self)
        self.worker.progress.connect(lambda done, total: self.notice.setText(f"Индексация: {done} из {total}"))
        self.worker.completed.connect(self._indexed)
        self.worker.failed.connect(lambda error: self.notice.setText(f"Не удалось добавить источник: {error}"))
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def _indexed(self, totals: ImportReport):
        self.notice.setText(
            f"Добавлено файлов: {totals.indexed_files} · фрагментов: {totals.indexed_chunks} · "
            f"пропущено: {totals.skipped_files}."
        )

    def _finished(self):
        if self.worker is not None:
            self.worker.deleteLater()
            self.worker = None
        for control in (self.add_files_button, self.add_folder_button, self.remove_button, self.category):
            control.setEnabled(True)
        self.refresh()

    def wait_for_worker(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.wait()

    def remove_selected(self):
        if self.busy:
            return
        item = self.sources.currentItem()
        if item is None:
            self.notice.setText("Выберите источник.")
            return
        path = str(item.data(Qt.ItemDataRole.UserRole))
        if self.pending_delete != path:
            self.pending_delete = path
            self.remove_button.setText("Подтвердить")
            self.notice.setText("Нажмите «Подтвердить» ещё раз. Исходный файл останется на месте.")
            return
        try:
            self.store.delete_source(path)
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            self.notice.setText(f"Не удалось удалить источник: {exc}")
            return
        self.pending_delete = None
        self.remove_button.setText("Удалить")
        self.refresh()
        self.notice.setText("Источник удалён только из архива.")


class ModelPage(QWidget):
    requested = Signal(str)

    def __init__(self, current_model_id: str, parent=None):
        super().__init__(parent)
        self.current_id = current_model_id
        layout = page_layout(self, "Модель", "Чак • Локальный разум Кастиэля.")
        self.active_label = secondary()
        layout.addWidget(self.active_label)
        self.model_combo = QComboBox()
        for model in MODEL_OPTIONS:
            self.model_combo.addItem(model.name, model.id)
        self.model_combo.setCurrentIndex(max(0, self.model_combo.findData(current_model_id)))
        self.model_combo.currentIndexChanged.connect(self._update_description)
        layout.addWidget(secondary("Выберите модель"))
        layout.addWidget(self.model_combo)
        self.description = QLabel()
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        layout.addWidget(secondary(
            "Модель скачивается при первом запросе и остаётся в локальном кэше. "
            "Для компьютера с 12 ГБ RAM рекомендуются Qwen3 0.6B–4B. "
            "Более крупным моделям нужны дополнительная память и место."
        ))
        layout.addStretch(1)
        self.notice = secondary()
        layout.addWidget(self.notice)
        row = QHBoxLayout()
        self.apply_button = QPushButton("Применить")
        self.apply_button.setProperty("primary", True)
        self.reset_button = QPushButton("Вернуть текущую")
        self.apply_button.clicked.connect(lambda: self.requested.emit(str(self.model_combo.currentData())))
        self.reset_button.clicked.connect(self.reset_selection)
        row.addWidget(self.apply_button)
        row.addWidget(self.reset_button)
        layout.addLayout(row)
        self._update_description()
        self.set_active(current_model_id)

    def _update_description(self):
        option = get_model_option(str(self.model_combo.currentData()))
        self.description.setText(option.description)

    def set_active(self, model_id: str):
        self.current_id = model_id
        self.active_label.setText(f"Активная модель: {get_model_option(model_id).name}")
        self.reset_selection()

    def reset_selection(self):
        self.model_combo.setCurrentIndex(max(0, self.model_combo.findData(self.current_id)))
        self.notice.setText("Выбор сохранится после нажатия «Применить».")

    def set_busy(self, busy: bool):
        self.apply_button.setEnabled(not busy)
        if busy:
            self.notice.setText("Дождитесь текущего ответа, чтобы сменить модель.")
        elif self.notice.text() == "Дождитесь текущего ответа, чтобы сменить модель.":
            self.notice.setText("Можно выбрать другую модель.")


class FilePage(QWidget):
    attached = Signal(str, str)
    cleared = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = page_layout(self, "Выбрать файл", "Кроули • Наблюдатель читает только выбранный текст.")
        layout.addWidget(secondary("Путь к файлу внутри папки CASTIEL"))
        self.path_input = QLineEdit()
        self.path_input.setPlaceholderText("Например: docs/заметки.md")
        self.browse_button = QPushButton("Обзор…")
        self.browse_button.clicked.connect(self.browse)
        row = QHBoxLayout()
        row.addWidget(self.path_input, 1)
        row.addWidget(self.browse_button)
        layout.addLayout(row)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("После выбора файла появится его текстовый фрагмент.")
        layout.addWidget(self.preview, 1)
        self.notice = secondary("До 1 МБ. В запрос попадут первые 5000 символов. Содержимое не сохраняется в долговременную память.")
        layout.addWidget(self.notice)
        self.attach_button = QPushButton("Прикрепить к чату")
        self.attach_button.setProperty("primary", True)
        self.clear_button = QPushButton("Убрать файл")
        self.attach_button.clicked.connect(self.attach)
        self.clear_button.clicked.connect(self.clear)
        row = QHBoxLayout()
        row.addWidget(self.attach_button)
        row.addWidget(self.clear_button)
        layout.addLayout(row)

    def browse(self):
        filters = " ".join(f"*{extension}" for extension in sorted(ALLOWED_EXTENSIONS))
        selected, _ = QFileDialog.getOpenFileName(
            self, "Выберите текстовый файл CASTIEL", str(PROJECT_ROOT),
            f"Текст и исходный код ({filters});;Все файлы (*.*)",
        )
        if selected:
            self.path_input.setText(selected)
            self.load_preview()

    def load_preview(self) -> tuple[str, str] | None:
        text = self.path_input.text().strip()
        if not text:
            self.notice.setText("Выберите файл или введите путь.")
            return None
        try:
            path = Path(text).expanduser()
            if not path.is_absolute():
                path = PROJECT_ROOT / path
            resolved = path.resolve(strict=True)
            if not resolved.is_file() or not is_within_project(resolved):
                raise ValueError("Можно выбрать только файл внутри папки CASTIEL.")
            if resolved.suffix.casefold() not in ALLOWED_EXTENSIONS:
                raise ValueError("Этот тип файла не поддерживается для текстового анализа.")
            if resolved.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("Файл больше 1 МБ; выберите файл поменьше.")
            content = resolved.read_text(encoding="utf-8-sig", errors="replace")
            if "\x00" in content:
                raise ValueError("Выберите текстовый файл, а не бинарный.")
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            self.preview.clear()
            self.notice.setText(f"Не удалось открыть: {exc}")
            return None
        relative = resolved.relative_to(PROJECT_ROOT).as_posix()
        self.preview.setPlainText(content[:5_000])
        self.notice.setText(f"Готов к прикреплению: {relative} · только следующий запрос.")
        return relative, content[:5_000]

    def attach(self):
        selection = self.load_preview()
        if selection:
            self.attached.emit(*selection)

    def clear(self, emit: bool = True):
        self.path_input.clear()
        self.preview.clear()
        self.notice.setText("Файл не выбран.")
        if emit:
            self.cleared.emit()
