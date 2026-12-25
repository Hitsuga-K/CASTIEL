"""Embedded workspace regression tests using real Qt and temporary stores."""
import os
from pathlib import Path
import tempfile
import time
import unittest

from castiel.config.paths import PROJECT_ROOT
from castiel.config.settings import SettingsStore
from castiel.core.chat_service import ChatService
from castiel.knowledge.store import KnowledgeStore
from castiel.llm.model_downloads import DownloadStatus
from castiel.llm.models import MODEL_OPTIONS, get_model_option
from castiel.memory.store import MemoryStore
from castiel.tools.registry import AppRegistry
from test_context_compaction import FakeLLM

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog
    from castiel.ui.main_window import ChatWindow
    from castiel.ui.monochrome_theme import PAGE_THEMES
except ImportError:
    QApplication = None


class SelectableFake(FakeLLM):
    def __init__(self):
        super().__init__()
        self.context_window = 4096
        self.model = MODEL_OPTIONS[0]
        self.selections = []
        self.model_downloads = type("FakeDownloads", (), {
            "status": lambda self, option: DownloadStatus("installed", option.size_bytes, option.size_bytes),
            "free_bytes": lambda self: 80_000_000_000,
        })()

    def select_model(self, model_id):
        self.selections.append(model_id)
        self.model = get_model_option(model_id)
        return self.model

    def shutdown(self):
        pass


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class WorkspaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT)
        self.directory = Path(self.temp.name)
        self.memory = MemoryStore(self.directory / "chat.sqlite")
        self.knowledge = KnowledgeStore(self.directory / "archive.sqlite")
        self.settings = SettingsStore(self.directory / "settings.json")
        self.llm = SelectableFake()
        self.memory.add_chat("user", "Первое сообщение")
        self.memory.add_chat("assistant", "Первый ответ")
        self.service = ChatService(self.llm, self.memory, AppRegistry(), knowledge=self.knowledge)
        self.window = ChatWindow(self.service, self.memory, self.knowledge, self.settings)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.wait_for_worker()
        self.window.shutdown_window()
        self.app.processEvents()
        self.knowledge.close()
        self.memory.close()
        self.temp.cleanup()

    def _wait(self, predicate, timeout_ms=3000):
        deadline = time.monotonic() + timeout_ms / 1000
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(predicate())

    def test_all_pages_same_window_art_and_draft_preserved(self):
        w = self.window
        w.animations.setChecked(False)
        w.input.setPlainText("Черновик, не отправлять")
        transcript = w.transcript.toPlainText()
        initial = {id(item) for item in self.app.topLevelWidgets() if item.isVisible()}
        for name in ("model", "archive", "memory", "file"):
            QTest.mouseClick(w.nav_buttons[name], Qt.MouseButton.LeftButton)
            self.app.processEvents()
            self.assertEqual(w.current_page, name)
            self.assertIs(w.stack.currentWidget(), w.pages[name])
            self.assertEqual(w.character_rail._theme.asset, PAGE_THEMES[name].asset)
            self.assertFalse(w.character_rail._portrait.isNull())
            self.assertFalse(w.character_rail._symbol.isNull())
            actual = {id(item) for item in self.app.topLevelWidgets() if item.isVisible()}
            self.assertEqual(actual, initial)
            self.assertFalse(any(isinstance(item, QDialog) and item.isVisible() for item in self.app.topLevelWidgets()))
        w.go_back()
        self.assertEqual(w.current_page, "memory")
        w.navigate("chat")
        self.assertEqual(w.input.toPlainText(), "Черновик, не отправлять")
        self.assertEqual(w.transcript.toPlainText(), transcript)
        w.close()
        self.assertFalse(w.isVisible())
        w.open_chat_page()
        self.assertTrue(w.isVisible())
        self.assertEqual(w.input.toPlainText(), "Черновик, не отправлять")

    def test_transition_rapid_navigation_and_persistent_disable(self):
        w = self.window
        self.assertTrue(w.animations.isChecked())
        w.navigate("archive")
        self.assertIsNotNone(w._transition)
        self.assertIsNotNone(w.character_rail._previous)
        w.navigate("model")
        w.navigate("memory")
        self._wait(lambda: w._transition is None and w.character_rail._previous is None)
        self.assertEqual(w.current_page, "memory")
        self.assertEqual(w.stack.currentWidget().pos(), QPoint(0, 0))
        self.assertIsNone(w.stack.currentWidget().graphicsEffect())
        self.assertEqual(w.character_rail.get_progress(), 1.0)
        w.animations.setChecked(False)
        self.assertFalse(self.settings.value.ui_animations)
        w.navigate("file")
        self.assertIsNone(w._transition)
        self.assertIsNone(w.character_rail._previous)

    def test_single_orbital_progress_drives_page_and_rail(self):
        w = self.window
        self.assertTrue(w.animations.isChecked())
        w.navigate("archive")
        anim = w._transition
        self.assertIsNotNone(anim)
        self.assertEqual(anim.duration(), 410)
        self.assertTrue(w.transition_overlay.isVisible())
        # Scrub the actual Qt animation deterministically, not a mock effect.
        anim.pause()
        anim.setCurrentTime(205)
        self.app.processEvents()
        self.assertAlmostEqual(w.transition_overlay.progress, .5, delta=.02)
        self.assertAlmostEqual(w.character_rail.get_progress(), .5, delta=.02)
        self.assertFalse(w.transition_overlay.old_snapshot.isNull())
        self.assertFalse(w.transition_overlay.new_snapshot.isNull())
        self.assertIsNotNone(w.character_rail._previous)
        self.assertIsNone(w.stack.currentWidget().graphicsEffect())
        # Reduced motion during the transition must release both cached pages.
        w.animations.setChecked(False)
        self.assertIsNone(w._transition)
        self.assertFalse(w.transition_overlay.isVisible())
        self.assertTrue(w.transition_overlay.old_snapshot.isNull())
        self.assertTrue(w.transition_overlay.new_snapshot.isNull())
        self.assertIsNone(w.character_rail._previous)
        self.assertEqual(w.character_rail.get_progress(), 1)
        self.assertEqual(w.current_page, "archive")

    def test_resize_mid_orbit_reveals_current_page_and_releases_cache(self):
        w = self.window
        w.navigate("model")
        self.assertTrue(w.transition_overlay.isVisible())
        w._transition.pause()
        w._transition.setCurrentTime(165)
        w.resize(820, 560)
        self.app.processEvents()
        self.assertIsNone(w._transition)
        self.assertFalse(w.transition_overlay.isVisible())
        self.assertTrue(w.transition_overlay.old_snapshot.isNull())
        self.assertIsNone(w.character_rail._previous)
        self.assertEqual(w.current_page, "model")

    def test_memory_add_edit_delete_and_draft_across_pages(self):
        w = self.window
        w.animations.setChecked(False)
        w.navigate("memory")
        page = w.memory_page
        QTest.mouseClick(page.add_button, Qt.MouseButton.LeftButton)
        page.editor.setPlainText("Новая запись")
        w.navigate("chat")
        w.navigate("memory")
        self.assertEqual(page.editor.toPlainText(), "Новая запись")
        QTest.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.memory.list_memories()[0]["content"], "Новая запись")
        page.items.setCurrentRow(0)
        QTest.mouseClick(page.edit_button, Qt.MouseButton.LeftButton)
        page.editor.setPlainText("Исправленная запись")
        QTest.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.memory.list_memories()[0]["content"], "Исправленная запись")
        page.items.setCurrentRow(0)
        QTest.mouseClick(page.delete_button, Qt.MouseButton.LeftButton)
        self.assertEqual(len(self.memory.list_memories()), 1)
        self.assertEqual(page.delete_button.text(), "Подтвердить")
        QTest.mouseClick(page.delete_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.memory.list_memories(), [])

    def test_archive_background_index_and_remove_keep_source_file(self):
        w = self.window
        w.animations.setChecked(False)
        w.navigate("archive")
        source = self.directory / "source.txt"
        source.write_text("Учебный источник для проверки архива.", encoding="utf-8")
        page = w.archive_page
        page.index_paths([source])
        self.assertIn("Индексация", page.notice.text())
        w.navigate("chat")
        self._wait(lambda: page.worker is None)
        w.navigate("archive")
        self.assertEqual(len(self.knowledge.list_sources()), 1)
        self.assertEqual(page.sources.count(), 1)
        self.assertIn("Добавлено файлов: 1", page.notice.text())
        page.sources.setCurrentRow(0)
        QTest.mouseClick(page.remove_button, Qt.MouseButton.LeftButton)
        self.assertEqual(len(self.knowledge.list_sources()), 1)
        QTest.mouseClick(page.remove_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.knowledge.list_sources(), [])
        self.assertTrue(source.is_file())

    def test_model_selection_updates_service_status_and_resists_busy(self):
        w = self.window
        w.animations.setChecked(False)
        w.navigate("model")
        page = w.model_page
        model = MODEL_OPTIONS[1]
        emitted = []
        w.model_selection_changed.connect(emitted.append)
        page.model_combo.setCurrentIndex(page.model_combo.findData(model.id))
        QTest.mouseClick(page.apply_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.llm.model.id, model.id)
        self.assertEqual(emitted[-1].id, model.id)
        self.assertIn(model.name, w.status.text())
        self.assertEqual(page.current_id, model.id)
        page.set_busy(True)
        self.assertFalse(page.apply_button.isEnabled())
        page.set_busy(False)
        self.assertTrue(page.apply_button.isEnabled())

    def test_model_download_button_worker_background_and_apply(self):
        from castiel.llm.model_downloads import DownloadProgress
        import threading
        page = self.window.model_page
        model = MODEL_OPTIONS[1]
        installed = threading.Event()
        started = threading.Event()
        release = threading.Event()

        class TestDownloads:
            def status(self, option):
                ready = option.id != model.id or installed.is_set()
                return DownloadStatus("installed" if ready else "missing",
                                      option.size_bytes if ready else 0, option.size_bytes)
            def free_bytes(self):
                return 80_000_000_000
            def download(self, option, cancel, callback):
                started.set()
                callback(DownloadProgress(option.size_bytes // 2, option.size_bytes, 1024, "Загрузка"))
                release.wait(2)
                if not cancel.is_set():
                    installed.set()
                    callback(DownloadProgress(option.size_bytes, option.size_bytes, 0, "Готово"))
                else:
                    from castiel.llm.model_downloads import DownloadCancelled
                    raise DownloadCancelled("Отмена")

        page.store = TestDownloads()
        self.window.animations.setChecked(False)
        self.window.navigate("model")
        page.choose(model.id)
        self.assertFalse(started.is_set())
        self.assertFalse(page.apply_button.isEnabled())
        self.assertTrue(page.download_button.isEnabled())
        try:
            QTest.mouseClick(page.download_button, Qt.MouseButton.LeftButton)
            self._wait(started.is_set)
            self._wait(lambda: page.progress.value() == 500)
            self.assertTrue(page.cancel_button.isEnabled())
            self.window.navigate("chat")
            self.assertEqual(self.window.current_page, "chat")
            self.assertEqual(self.llm.model.id, MODEL_OPTIONS[0].id)
        finally:
            release.set()
        self._wait(lambda: page.worker is None)
        self.window.navigate("model")
        self.assertTrue(page.apply_button.isEnabled())
        QTest.mouseClick(page.apply_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.llm.model.id, model.id)

    def test_file_attach_and_actual_chat_worker_preserve_draft(self):
        w = self.window
        w.animations.setChecked(False)
        source = self.directory / "attachment.md"
        source.write_text("Файл пользователя: тестовый текст.", encoding="utf-8")
        draft = "Прочитай этот файл"
        w.input.setPlainText(draft)
        w.navigate("file")
        page = w.file_page
        page.path_input.setText(str(source.relative_to(PROJECT_ROOT)))
        QTest.mouseClick(page.attach_button, Qt.MouseButton.LeftButton)
        self.assertEqual(w.current_page, "chat")
        self.assertEqual(w.input.toPlainText(), draft)
        self.assertIn("attachment.md", w._selected_file[0])
        self.assertIn("тестовый текст", w._selected_file[1])
        w.navigate("memory")
        w.navigate("chat")
        self.assertIn("attachment.md", w.file_label.text())
        self.llm.answer = "Файл прочитан."
        QTest.mouseClick(w.send_button, Qt.MouseButton.LeftButton)
        w.navigate("archive")
        self._wait(lambda: w._worker is None)
        self.assertIn("Файл пользователя", self.llm.chat_calls[-1][0]["content"])
        self.assertIn("Файл прочитан.", w.transcript.toPlainText())
        self.assertIsNone(w._selected_file)
        self.assertEqual(w.input.toPlainText(), "")

    def test_invalid_file_shows_inline_error_without_attachment(self):
        w = self.window
        w.animations.setChecked(False)
        w.navigate("file")
        w.file_page.path_input.setText("not-a-real-file.md")
        QTest.mouseClick(w.file_page.attach_button, Qt.MouseButton.LeftButton)
        self.assertEqual(w.current_page, "file")
        self.assertIsNone(w._selected_file)
        self.assertIn("Не удалось открыть", w.file_page.notice.text())

    def test_minimum_size_keeps_select_file_visible(self):
        w = self.window
        w.animations.setChecked(False)
        w.resize(760, 540)
        self.app.processEvents()
        button = w.nav_buttons["file"]
        self.assertEqual(button.text(), "Выбрать файл")
        self.assertGreater(button.width(), button.fontMetrics().horizontalAdvance(button.text()) + 32)
        self.assertGreater(w.stack.width(), 300)
        self.assertGreater(w.character_rail.width(), 150)
        for key in ("chat", "archive", "memory", "model", "file"):
            w.navigate(key)
            self.app.processEvents()
            self.assertGreaterEqual(w.stack.currentWidget().width(), 300)


if __name__ == "__main__":
    unittest.main()
