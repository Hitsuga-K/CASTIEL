from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from castiel.memory.store import MemoryStore

from castiel.ui.popup_theme import style_dialog, dialog_notice


class MemoryDialog(QDialog):
    def __init__(self, store: MemoryStore, parent=None) -> None:
        super().__init__(parent)
        style_dialog(self)
        self.store = store
        self.setWindowTitle("Ангельская память")
        self.resize(540, 360)

        self.items = QListWidget()
        self.items.itemDoubleClicked.connect(lambda _item: self.edit_selected())

        self.add_button = QPushButton("Добавить")
        self.edit_button = QPushButton("Исправить")
        self.delete_button = QPushButton("Удалить")
        self.add_button.clicked.connect(self.add_memory)
        self.edit_button.clicked.connect(self.edit_selected)
        self.delete_button.clicked.connect(self.delete_selected)

        row = QHBoxLayout()
        row.addWidget(self.add_button)
        row.addWidget(self.edit_button)
        row.addWidget(self.delete_button)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addWidget(self.items)
        layout.addLayout(row)
        layout.addWidget(buttons)
        self.refresh()

    def refresh(self) -> None:
        self.items.clear()
        for memory in self.store.list_memories():
            item = QListWidgetItem(str(memory["content"]))
            item.setData(256, int(memory["id"]))
            self.items.addItem(item)

    def add_memory(self) -> None:
        content, accepted = QInputDialog.getMultiLineText(
            self,
            "Новое воспоминание",
            "Что сохранить в долговременную память?",
        )
        if accepted and content.strip():
            self.store.add_memory(content)
            self.refresh()

    def edit_selected(self) -> None:
        item = self.items.currentItem()
        if item is None:
            return
        content, accepted = QInputDialog.getMultiLineText(
            self,
            "Исправить воспоминание",
            "Текст воспоминания:",
            item.text(),
        )
        if accepted and content.strip():
            memory_id = int(item.data(256))
            self.store.update_memory(memory_id, content)
            self.refresh()

    def delete_selected(self) -> None:
        item = self.items.currentItem()
        if item is None:
            return
        answer = dialog_notice(
            self,
            "Удалить воспоминание",
            "Удалить выбранную запись из долговременной памяти?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.store.delete_memory(int(item.data(256)))
            self.refresh()
