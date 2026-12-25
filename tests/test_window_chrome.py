"""Actual Qt custom titlebar/edge controls and pure DPI-safe geometry tests."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from castiel.config.paths import PROJECT_ROOT
from castiel.config.settings import SettingsStore
from castiel.core.chat_service import ChatService
from castiel.knowledge.store import KnowledgeStore
from castiel.llm.models import MODEL_OPTIONS
from castiel.memory.store import MemoryStore
from castiel.tools.registry import AppRegistry
from test_context_compaction import FakeLLM

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from castiel.ui.main_window import ChatWindow
    from castiel.ui.window_chrome import LEFT, RIGHT, TOP, BOTTOM, resized_geometry, maximized_work_area
except ImportError:
    QApplication=None


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class GeometryTest(unittest.TestCase):
    def test_all_edges_corners_and_minimum(self):
        start=QRect(100,200,800,600)
        minimum=QSize(760,540);maximum=QSize(2000,2000)
        cases={
            LEFT:QRect(60,200,840,600),
            RIGHT:QRect(100,200,760,600),
            TOP:QRect(100,170,800,630),
            BOTTOM:QRect(100,200,800,570),
            LEFT|TOP:QRect(60,170,840,630),
            RIGHT|TOP:QRect(100,170,760,630),
            LEFT|BOTTOM:QRect(60,200,840,570),
            RIGHT|BOTTOM:QRect(100,200,760,570),
        }
        for edges,expected in cases.items():
            self.assertEqual(resized_geometry(start,QPoint(-40,-30),edges,minimum,maximum),expected)
        self.assertEqual(resized_geometry(start,QPoint(500,500),LEFT|TOP,minimum,maximum),
                         QRect(140,260,760,540))

    def test_work_area_monitor_negative_origin_and_left_taskbar(self):
        self.assertEqual(maximized_work_area((0,0,1920,1080),(0,0,1920,1040)),(0,0,1920,1040))
        self.assertEqual(maximized_work_area((-2560,-1440,0,0),(-2500,-1440,0,-40)),(60,0,2500,1400))
        self.assertEqual(maximized_work_area((1920,0,5760,2160),(1920,48,5760,2160)),(0,48,3840,2112))


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class ChromeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=PROJECT_ROOT)
        base=Path(self.temp.name)
        self.memory=MemoryStore(base/"chat.sqlite")
        self.knowledge=KnowledgeStore(base/"archive.sqlite")
        self.settings=SettingsStore(base/"settings.json")
        model=FakeLLM();model.model=MODEL_OPTIONS[0]
        self.window=ChatWindow(ChatService(model,self.memory,AppRegistry(),knowledge=self.knowledge),
                               self.memory,self.knowledge,self.settings)
        self.window.animations.setChecked(False)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.wait_for_worker()
        self.window.shutdown_window()
        self.app.processEvents()
        self.knowledge.close();self.memory.close();self.temp.cleanup()

    def _mouse(self,target,kind,local,global_pos,button,buttons):
        event=QMouseEvent(kind,QPointF(local),QPointF(global_pos),button,buttons,Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(target,event)

    def test_titlebar_single_across_pages_normal_taskbar_window(self):
        w=self.window;bar=w.title_bar
        self.assertTrue(w.windowFlags() & Qt.WindowType.FramelessWindowHint)
        self.assertEqual(w.windowType(),Qt.WindowType.Window)
        self.assertEqual(bar.height(),32)
        self.assertEqual(bar.close_button.accessibleName(),"Закрыть")
        self.assertFalse(bar.close_button.icon().isNull())
        self.assertEqual(len(w._chrome.handles),8)
        for key in ("chat","archive","memory","model","file"):
            w.navigate(key);self.app.processEvents()
            self.assertIs(w.title_bar,bar)
            self.assertTrue(bar.isVisible())

    def test_minimize_maximize_restore_and_close_hide(self):
        w=self.window;bar=w.title_bar
        QTest.mouseClick(bar.minimize_button,Qt.MouseButton.LeftButton)
        self.assertTrue(w.isMinimized())
        w.showNormal();self.app.processEvents()
        normal=QRect(w.geometry())
        QTest.mouseClick(bar.maximize_button,Qt.MouseButton.LeftButton)
        self.assertTrue(w.isMaximized())
        self.assertEqual(bar.maximize_button.accessibleName(),"Восстановить")
        self.assertTrue(all(not handle.isVisible() for handle in w._chrome.handles.values()))
        self.assertEqual(w._chrome.layout_box.contentsMargins().left(),0)
        QTest.mouseClick(bar.maximize_button,Qt.MouseButton.LeftButton)
        self.assertFalse(w.isMaximized())
        self.assertEqual(bar.maximize_button.accessibleName(),"Развернуть")
        self.assertTrue(all(handle.isVisible() for handle in w._chrome.handles.values()))
        self.assertEqual(w.size(),normal.size())
        w.input.setPlainText("Черновик")
        QTest.mouseClick(bar.close_button,Qt.MouseButton.LeftButton)
        self.assertFalse(w.isVisible())
        self.assertFalse(w._allow_close)
        w.open_chat_page()
        self.assertEqual(w.input.toPlainText(),"Черновик")

    def test_double_click_and_keyboard(self):
        w=self.window;bar=w.title_bar
        QTest.mouseDClick(bar,Qt.MouseButton.LeftButton,pos=QPoint(170,15))
        self.assertTrue(w.isMaximized())
        QTest.mouseDClick(bar,Qt.MouseButton.LeftButton,pos=QPoint(170,15))
        self.assertFalse(w.isMaximized())
        bar.maximize_button.setFocus()
        QTest.keyClick(bar.maximize_button,Qt.Key.Key_Space)
        self.assertTrue(w.isMaximized())
        QTest.keyClick(bar.maximize_button,Qt.Key.Key_Space)
        self.assertFalse(w.isMaximized())

    def test_titlebar_system_move_and_manual_fallback(self):
        w=self.window;bar=w.title_bar;local=QPoint(180,14)
        point=bar.mapToGlobal(local);destination=point+QPoint(35,25)
        left=Qt.MouseButton.LeftButton;none=Qt.MouseButton.NoButton
        old=w.pos()
        with patch("castiel.ui.window_chrome.try_system_move",return_value=False) as system:
            self._mouse(bar,QEvent.Type.MouseButtonPress,local,point,left,left)
            self._mouse(bar,QEvent.Type.MouseMove,local,destination,none,left)
            self._mouse(bar,QEvent.Type.MouseButtonRelease,local,destination,left,none)
            system.assert_called_once_with(w)
        self.assertEqual(w.pos(),old+QPoint(35,25))
        old=w.pos();point=bar.mapToGlobal(local);destination=point+QPoint(40,25)
        with patch("castiel.ui.window_chrome.try_system_move",return_value=True) as system:
            self._mouse(bar,QEvent.Type.MouseButtonPress,local,point,left,left)
            self._mouse(bar,QEvent.Type.MouseMove,local,destination,none,left)
            self._mouse(bar,QEvent.Type.MouseButtonRelease,local,destination,left,none)
            system.assert_called_once_with(w)
        self.assertEqual(w.pos(),old)

    def test_corner_system_resize_and_fallback(self):
        w=self.window;handle=w._chrome.handles[RIGHT|BOTTOM]
        local=QPoint(2,2);point=handle.mapToGlobal(local);dest=point+QPoint(45,35)
        left=Qt.MouseButton.LeftButton;none=Qt.MouseButton.NoButton
        old=w.size()
        with patch("castiel.ui.window_chrome.try_system_resize",return_value=False) as system:
            self._mouse(handle,QEvent.Type.MouseButtonPress,local,point,left,left)
            self._mouse(handle,QEvent.Type.MouseMove,local,dest,none,left)
            self._mouse(handle,QEvent.Type.MouseButtonRelease,local,dest,left,none)
            system.assert_called_once_with(w,RIGHT|BOTTOM)
        self.assertEqual(w.size(),old+QSize(45,35))
        self.assertIsNone(handle._start)


if __name__=="__main__":
    unittest.main()
