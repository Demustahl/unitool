import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import tempfile
import time
import unittest

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from unitool.ui import MainWindow


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        # Offscreen-плагин Windows сам не подхватывает системные шрифты.
        if os.name == "nt" and os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "segoeui.ttf"
            if font.exists():
                font_id = QFontDatabase.addApplicationFont(str(font))
                families = QFontDatabase.applicationFontFamilies(font_id)
                if families:
                    cls.app.setFont(QFont(families[0], 10))

    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        (root / ".tmp").mkdir(exist_ok=True)
        self.sandbox = tempfile.TemporaryDirectory(dir=root / ".tmp")
        self.addCleanup(self.sandbox.cleanup)
        self.source = Path(self.sandbox.name) / "source"
        self.target = Path(self.sandbox.name) / "target"
        self.source.mkdir()
        self.target.mkdir()
        self.window = MainWindow()
        self.window.show()
        self.addCleanup(self.window.close)

    def wait_worker(self):
        deadline = time.monotonic() + 10
        while self.window.worker is not None and time.monotonic() < deadline:
            self.app.processEvents()
            QTest.qWait(10)
        self.assertIsNone(self.window.worker, "Рабочий поток не завершился")

    def test_preview_selection_copy_and_invalidation(self):
        (self.source / "container_00123.key").write_bytes(b"first")
        (self.source / "container_456.key").write_bytes(b"second")
        self.window.source.setText(str(self.source))
        self.window.target.setText(str(self.target))
        self.window.numbers.setPlainText("| 00123 |\n| --- |\n| 456 |")
        self.window.search()
        self.wait_worker()
        self.assertEqual(self.window.table.rowCount(), 2)
        self.assertTrue(self.window.copy_button.isEnabled())
        self.window.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
        screenshot = Path(__file__).resolve().parents[1] / ".tmp" / "preview.png"
        self.assertTrue(self.window.grab().save(str(screenshot)))
        self.window.copy_button.click()
        self.wait_worker()
        self.assertEqual((self.target / "container_00123.key").read_bytes(), b"first")
        self.assertFalse((self.target / "container_456.key").exists())
        self.assertTrue((self.source / "container_00123.key").exists())
        self.assertIn("Успешно: 1", self.window.summary.text())
        self.assertFalse(self.window.copy_button.isEnabled())
        self.window.search()
        self.wait_worker()
        self.assertEqual(self.window.table.item(0, 4).text(), "Имя уже занято")
        self.window.numbers.setPlainText("789")
        self.assertEqual(self.window.table.rowCount(), 0)
        self.assertFalse(self.window.copy_button.isEnabled())


if __name__ == "__main__":
    unittest.main()
