"""Optional GUI integration smoke: real Qt main/QThread/SQLite, fake local LLM."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from castiel.config.paths import PROJECT_ROOT
from castiel.config.settings import SettingsStore
from castiel.knowledge.store import KnowledgeStore
from castiel.llm.models import MODEL_OPTIONS
from castiel.memory.store import MemoryStore
from test_context_compaction import FakeLLM

# Headless Linux only; a normal Windows pytest/unittest run can also use offscreen.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QEvent, QPointF, QTimer, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon
    from castiel import main as app_entry
    from castiel.ui.main_window import ChatWindow
    from castiel.ui.avatar_window import AvatarWindow
    from castiel.ui.sprite_pack import SpritePack
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class GuiContextTest(unittest.TestCase):
    def test_main_submission_compacts_and_displays_answer(self):
        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as tmp:
            directory = Path(tmp)
            memory_path = directory / "chat.sqlite"
            memory = MemoryStore(memory_path)
            for _ in range(10):
                memory.add_chat("user", "история " * 200)
                memory.add_chat("assistant", "ответ " * 100)
            memory.close()
            settings = SettingsStore(directory / "settings.json")
            model = FakeLLM()
            model.context_window = 2048
            model.model = MODEL_OPTIONS[0]
            model.answer = "Ответ после сжатия."
            model.shutdown = lambda: None
            observed = {}
            failures = []
            app = None

            def check_answer():
                try:
                    chat = observed["chat"]
                    if "Ответ после сжатия." in chat.transcript.toPlainText():
                        observed["done"] = True
                        app.quit()
                    else:
                        QTimer.singleShot(20, check_answer)
                except Exception as exc:
                    failures.append(exc)
                    app.quit()

            def submit():
                try:
                    chat = next(w for w in app.topLevelWidgets() if isinstance(w, ChatWindow))
                    observed["chat"] = chat
                    icon_sizes = {size.width() for size in app.windowIcon().availableSizes()}
                    self.assertEqual(icon_sizes, {16, 24, 32, 48, 64, 128, 256})
                    self.assertEqual({size.width() for size in chat.windowIcon().availableSizes()}, icon_sizes)
                    tray = app.findChild(QSystemTrayIcon)
                    self.assertIsNotNone(tray)
                    self.assertEqual(tray.icon().cacheKey(), app.windowIcon().cacheKey())
                    avatar = next(w for w in app.topLevelWidgets() if isinstance(w, AvatarWindow))
                    avatar.move(100, 100)
                    avatar.show()
                    app.processEvents()
                    # Validate actual designer frames through the production Qt loader.
                    counts = {"idle": 1, "walk": 8, "reading": 1, "thinking": 1, "sleep": 1,
                              "grab": 2, "fall": 2, "land": 2, "window_stand": 1,
                              "sit": 1, "climb": 6, "peek": 2}
                    for state, count in counts.items():
                        spec = avatar._sprite_pack.spec(state)
                        self.assertIsNotNone(spec, state)
                        self.assertEqual(len(spec.frames), count, state)
                        loaded = avatar._sprite_pack.load(state, 160, 1.5, state in {"walk", "climb", "peek"})
                        self.assertIsNotNone(loaded, state)
                        self.assertEqual(len(loaded[1]), count, state)
                        pixmap, region = loaded[1][0]
                        self.assertAlmostEqual(pixmap.devicePixelRatio(), 1.5)
                        self.assertFalse(region.isEmpty(), state)
                    self.assertEqual(avatar.motion.anchors["sit"], (128, 176))
                    # Old/partial pack fallback: no phase-2 frames or corrupted state.
                    partial_root = directory / "partial_pack"
                    shutil.copytree(avatar._sprite_pack.path / "idle", partial_root / "idle")
                    broken = partial_root / "fall"
                    broken.mkdir()
                    (broken / "0001.png").write_bytes(b"invalid image")
                    partial = SpritePack(partial_root)
                    self.assertIsNotNone(partial.load("grab", 160, 1, False))
                    self.assertIsNotNone(partial.load("fall", 160, 1, False))

                    point = avatar.avatar_label.geometry().center()
                    QTest.mouseClick(avatar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
                    self.assertTrue(avatar.command_frame.isVisible())
                    QTest.mouseClick(avatar.chat_button, Qt.MouseButton.LeftButton)
                    self.assertFalse(avatar.command_frame.isVisible())
                    self.assertTrue(chat.isVisible())

                    local = avatar.avatar_label.geometry().center()
                    original = avatar.mapToGlobal(local)
                    destination = original + type(original)(80, 60)
                    press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(local), QPointF(original),
                                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                        Qt.KeyboardModifier.NoModifier)
                    QApplication.sendEvent(avatar, press)
                    move = QMouseEvent(QEvent.Type.MouseMove, QPointF(local), QPointF(destination),
                                       Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                                       Qt.KeyboardModifier.NoModifier)
                    QApplication.sendEvent(avatar, move)
                    self.assertEqual(avatar.motion.state, "grab")
                    self.assertTrue(avatar._dragged)
                    release = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(local), QPointF(destination),
                                          Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                                          Qt.KeyboardModifier.NoModifier)
                    QApplication.sendEvent(avatar, release)
                    self.assertEqual(avatar.motion.state, "fall")
                    self.assertFalse(avatar.command_frame.isVisible())
                    self.assertIsNone(avatar._press_point)
                    avatar.hide()  # stop motion while testing actual chat worker

                    chat.input.setPlainText("Продолжи нашу тему")
                    chat.send_button.click()
                    QTimer.singleShot(20, check_answer)
                except Exception as exc:
                    failures.append(exc)
                    app.quit()

            def create_app(args):
                nonlocal app
                app = QApplication(args)
                QTimer.singleShot(50, submit)
                QTimer.singleShot(8000, app.quit)
                return app

            with (
                patch.object(app_entry, "QApplication", side_effect=create_app),
                patch.object(app_entry, "SettingsStore", return_value=settings),
                patch.object(app_entry, "MemoryStore", side_effect=lambda _: MemoryStore(memory_path)),
                patch.object(app_entry, "KnowledgeStore", side_effect=lambda _: KnowledgeStore(directory / "archive.sqlite")),
                patch.object(app_entry, "LlamaCppClient", return_value=model),
                patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=False),
                patch.object(app_entry, "dialog_notice", return_value=QMessageBox.StandardButton.Ok),
            ):
                self.assertEqual(app_entry.main(), 0)
            self.assertFalse(failures)
            self.assertTrue(observed.get("done"), "Qt chat did not display the response")
            self.assertTrue(model.summary_calls)
            self.assertEqual(model.chat_calls[-1][-1]["content"], "Продолжи нашу тему")
            reopened = MemoryStore(memory_path)
            try:
                self.assertTrue(reopened.chat_summary().content)
                self.assertEqual(len(reopened.recent_chat(limit=100)), 22)
            finally:
                reopened.close()
