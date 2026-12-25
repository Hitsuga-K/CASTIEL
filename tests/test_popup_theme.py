"""Actual Qt styling and menu signal checks using temporary settings."""
import os
from pathlib import Path
import tempfile
import unittest

from castiel.config.paths import PROJECT_ROOT
from castiel.config.settings import SettingsStore
from castiel.tools.registry import AppRegistry

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QPalette
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon
    from castiel.ui.avatar_window import AvatarWindow, SettingsDialog
    from castiel.ui.app_registry_dialog import AppRegistryDialog
    from castiel.ui.popup_theme import bind_tray_menu, install_popup_theme, make_menu, style_menu
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class PopupThemeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        install_popup_theme(cls.app)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT)
        self.path = Path(self.temp.name)
        self.settings = SettingsStore(self.path / "settings.json")

    def tearDown(self):
        self.app.processEvents()
        self.temp.cleanup()

    def test_command_panel_keeps_avatar_transparent_and_keyboard_signals(self):
        avatar = AvatarWindow(self.settings)
        avatar.show()
        avatar.show_command_bar()
        self.app.processEvents()
        self.assertTrue(avatar.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertIn("#090909", avatar.command_frame.styleSheet())
        self.assertNotIn("#17212b", avatar.command_frame.styleSheet())
        self.assertEqual(avatar.command_input.palette().color(QPalette.ColorRole.PlaceholderText).name(), "#aaaaaa")
        self.assertTrue(avatar.command_frame.isVisible())
        submitted = []
        avatar.submit_command.connect(submitted.append)
        avatar.command_input.setText("Проверка")
        QTest.keyClick(avatar.command_input, Qt.Key.Key_Return)
        self.assertEqual(submitted, ["Проверка"])
        self.assertFalse(avatar.command_frame.isVisible())
        avatar.show_command_bar()
        QTest.keyClick(avatar.command_input, Qt.Key.Key_Escape)
        self.assertFalse(avatar.command_frame.isVisible())
        avatar.hide()

    def test_avatar_menu_checked_actions_and_signals_stay_intact(self):
        avatar = AvatarWindow(self.settings)
        menu = avatar._build_context_menu()
        actions = {a.text(): a for a in menu.actions() if not a.isSeparator()}
        self.assertTrue(actions["Случайные прогулки и поведение"].isChecked())
        self.assertTrue(actions["Взаимодействие с окнами"].isChecked())
        self.assertFalse(actions["Режим сна"].isChecked())
        self.assertIn("QMenu::indicator:checked", menu.styleSheet())
        self.assertIn("#FFFFFF", menu.styleSheet())
        actions["Случайные прогулки и поведение"].trigger()
        self.assertFalse(avatar.motion.enabled)
        actions["Взаимодействие с окнами"].trigger()
        self.assertFalse(avatar.motion.windows_enabled)
        opened = []
        avatar.open_chat.connect(lambda: opened.append(True))
        actions["Открыть чат"].trigger()
        self.assertEqual(opened, [True])
        menu.close()
        avatar.hide()

    def test_windows_tray_context_uses_qt_popup_and_submenu(self):
        menu = make_menu()
        menu.addAction("Открыть чат")
        submenu = style_menu(menu.addMenu("Модели Qwen"))
        action = submenu.addAction("Qwen3 0.6B")
        action.setCheckable(True)
        action.setChecked(True)
        menu.addAction("Выход")
        self.assertIn("right-arrow", submenu.styleSheet())
        tray = QSystemTrayIcon()
        bind_tray_menu(tray, menu, windows=True)
        self.assertIsNone(tray.contextMenu())
        tray.activated.emit(QSystemTrayIcon.ActivationReason.Context)
        QTest.qWait(40)
        self.assertTrue(menu.isVisible())
        menu.hide()
        tray2 = QSystemTrayIcon()
        menu2 = make_menu()
        bind_tray_menu(tray2, menu2, windows=False)
        self.assertIs(tray2.contextMenu(), menu2)

    def test_settings_and_registry_are_dark_and_save_still_works(self):
        dialog = SettingsDialog(self.settings)
        self.assertEqual(dialog.objectName(), "castielDialog")
        self.assertIn("QSlider::handle", dialog.styleSheet())
        self.assertEqual(dialog.palette().color(QPalette.ColorRole.Window).name(), "#000000")
        dialog.size_slider.setValue(170)
        dialog.accept()
        self.assertEqual(self.settings.value.avatar_size, 170)
        registry_path = self.path / "apps.json"
        registry_path.write_text('{"apps":[]}', encoding="utf-8")
        registry = AppRegistryDialog(AppRegistry(registry_path))
        self.assertEqual(registry.palette().color(QPalette.ColorRole.Window).name(), "#000000")
        self.assertIn("QListWidget", registry.styleSheet())
        registry.close()
