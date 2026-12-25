"""ICO resources, platform identity, and real Qt smoke tests."""
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch, Mock

from castiel.config.paths import PROJECT_ROOT
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon
    from castiel.ui.app_icon import castiel_icon, set_windows_app_identity, APP_USER_MODEL_ID
except ImportError:
    QApplication = None


class IconResourceTest(unittest.TestCase):
    def test_ico_contains_all_required_sizes(self):
        blob = (PROJECT_ROOT / "assets/interface/icon/castiel.ico").read_bytes()
        self.assertEqual(struct.unpack_from("<HHH", blob), (0, 1, 7))
        sizes = []
        for i in range(7):
            w, h, _, _, planes, bits, length, offset = struct.unpack_from("<BBBBHHII", blob, 6 + 16*i)
            w, h = w or 256, h or 256
            sizes.append(w)
            self.assertEqual((w, planes, bits), (h, 1, 32))
            self.assertLessEqual(offset + length, len(blob))
            self.assertEqual(blob[offset:offset+8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack_from(">II", blob, offset+16), (w,h))
        self.assertEqual(sizes, [16,24,32,48,64,128,256])


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class QtAppIconTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_qt_icon_renders_each_size_and_tray_uses_it(self):
        icon = castiel_icon()
        self.assertFalse(icon.isNull())
        self.assertEqual({s.width() for s in icon.availableSizes()}, {16,24,32,48,64,128,256})
        for size in (16,24,32,48,64,128,256):
            pm = icon.pixmap(QSize(size,size))
            self.assertFalse(pm.isNull())
            self.assertEqual(pm.size(), QSize(size,size))
        previous = self.app.windowIcon()
        try:
            self.app.setWindowIcon(icon)
            tray = QSystemTrayIcon(self.app.windowIcon(), self.app)
            self.assertEqual(tray.icon().cacheKey(), icon.cacheKey())
        finally:
            self.app.setWindowIcon(previous)

    def test_missing_asset_falls_back_to_qt_icon(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertFalse(castiel_icon(Path(temp)).isNull())

    def test_app_user_model_id_is_windows_only_and_handles_failure(self):
        with patch("castiel.ui.app_icon.sys.platform","linux"):
            self.assertFalse(set_windows_app_identity())
        shell = Mock()
        shell.SetCurrentProcessExplicitAppUserModelID.return_value = 0
        with patch("castiel.ui.app_icon.sys.platform","win32"), patch(
            "castiel.ui.app_icon.ctypes.WinDLL",return_value=shell,create=True
        ):
            self.assertTrue(set_windows_app_identity())
            shell.SetCurrentProcessExplicitAppUserModelID.assert_called_once_with(APP_USER_MODEL_ID)
            shell.SetCurrentProcessExplicitAppUserModelID.return_value = -1
            self.assertFalse(set_windows_app_identity())
        with patch("castiel.ui.app_icon.sys.platform","win32"), patch(
            "castiel.ui.app_icon.ctypes.WinDLL",side_effect=OSError,create=True
        ):
            self.assertFalse(set_windows_app_identity())
