from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from castiel.config.paths import PROJECT_ROOT
from castiel.knowledge.store import ImportReport, KnowledgeStore


CATEGORY_LABELS = {
    "project": "Проект / инструкция",
    "canon": "Канон «Сверхъестественного»",
    "unverified": "Неподтверждённый материал",
}

from castiel.ui.popup_theme import style_dialog, dialog_notice


class KnowledgeDialog(QDialog):
    def __init__(self, store: KnowledgeStore, parent=None) -> None:
        super().__init__(parent)
        style_dialog(self)
        self.store = store
        self.setWindowTitle("Ангельский архив")
        self.resize(700, 460)

        description = QLabel(
            "Добавляйте только нужные файлы или папки внутри папки CASTIEL. "
            "Индексация не запускается автоматически. Поддерживаются текстовые "
            "документы, код и конфигурация."
        )
        description.setWordWrap(True)

        self.category = QComboBox()
        for key, label in CATEGORY_LABELS.items():
            self.category.addItem(label, key)

        self.sources = QListWidget()
        self.add_folder_button = QPushButton("Добавить папку")
        self.add_files_button = QPushButton("Добавить файлы")
        self.remove_button = QPushButton("Удалить из архива")
        self.add_folder_button.clicked.connect(self.add_folder)
        self.add_files_button.clicked.connect(self.add_files)
        self.remove_button.clicked.connect(self.remove_selected)

        source_row = QHBoxLayout()
        source_row.addWidget(QLabel("Тип источника:"))
        source_row.addWidget(self.category, 1)

        action_row = QHBoxLayout()
        action_row.addWidget(self.add_folder_button)
        action_row.addWidget(self.add_files_button)
        action_row.addWidget(self.remove_button)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addWidget(description)
        layout.addLayout(source_row)
        layout.addWidget(self.sources, 1)
        layout.addLayout(action_row)
        layout.addWidget(buttons)
        self.refresh()

    def refresh(self) -> None:
        self.sources.clear()
        for source in self.store.list_sources():
            category = CATEGORY_LABELS.get(str(source["category"]), "Источник")
            item = QListWidgetItem(
                f"{source['relative_path']}  —  {category}  ·  {source['chunk_count']} фрагм."
            )
            item.setData(Qt.ItemDataRole.UserRole, source["relative_path"])
            self.sources.addItem(item)

    def add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Выберите папку внутри папки CASTIEL",
            str(PROJECT_ROOT),
        )
        if folder:
            self._index_paths([Path(folder)])

    def add_files(self) -> None:
        files, _selected_filter = QFileDialog.getOpenFileNames(
            self,
            "Выберите файлы внутри папки CASTIEL",
            str(PROJECT_ROOT),
            "Текст и исходный код (*.md *.txt *.rst *.py *.json *.toml *.yaml *.yml *.ini *.cfg *.csv);;Все файлы (*.*)",
        )
        if files:
            self._index_paths([Path(file) for file in files])

    def _index_paths(self, paths: list[Path]) -> None:
        category = str(self.category.currentData())
        totals = ImportReport(0, 0, 0)
        try:
            for path in paths:
                report = self.store.index_path(path, category)
                totals = ImportReport(
                    totals.indexed_files + report.indexed_files,
                    totals.indexed_chunks + report.indexed_chunks,
                    totals.skipped_files + report.skipped_files,
                )
        except (OSError, ValueError) as exc:
            dialog_notice(self, "Ангельский архив", str(exc))
            self.refresh()
            return

        self.refresh()
        dialog_notice(
            self,
            "Ангельский архив",
            f"Добавлено файлов: {totals.indexed_files}\n"
            f"Фрагментов для поиска: {totals.indexed_chunks}\n"
            f"Пропущено неподходящих или слишком больших файлов: {totals.skipped_files}",
        )

    def remove_selected(self) -> None:
        item = self.sources.currentItem()
        if item is None:
            return
        relative_path = str(item.data(Qt.ItemDataRole.UserRole))
        answer = dialog_notice(
            self,
            "Удалить источник",
            f"Удалить {relative_path} из локального архива? Исходный файл останется на месте.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.store.delete_source(relative_path)
            self.refresh()
