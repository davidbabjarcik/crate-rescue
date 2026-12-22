"""Drives the window from the scan to the repair, without a screen."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtCore import QEventLoop, Qt, QThread      # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QPushButton      # noqa: E402

from crate_rescue import export, theme, ui      # noqa: E402
from tests import fakeusb as F      # noqa: E402


@pytest.fixture
def window(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    monkeypatch.setattr(ui, "mounted", lambda: [tmp_path / "SUNSET", tmp_path / "not a drive"])
    monkeypatch.setattr(ui.QStandardPaths, "writableLocation", lambda _: str(tmp_path / "Documents"))
    messages = []

    class Sheet(ui.Sheet):
        def exec(self):
            messages.append(self.findChildren(ui.QLabel)[0].text())
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ui, "Sheet", Sheet)
    data = F.cut_out(F.build_pdb(F.standard_rows()), 0, 2)
    F.build_drive(tmp_path / "SUNSET", data)
    window = ui.MainWindow()
    window.messages = messages
    window.show()
    yield window
    window.close()


def wait(window, ready=lambda: True):
    end = time.monotonic() + 30
    while window.busy or not ready():
        assert time.monotonic() < end, "timed out"
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)


def find(window, name):
    return window.tree.findItems(name, Qt.MatchFlag.MatchRecursive)[0]


def cell(window, row, column):
    return window.model.index(row, column).data()


def test_from_scan_to_repair(window, tmp_path, monkeypatch):
    wait(window, lambda: window.drives.count() and window.scan_button.isEnabled())
    assert window.drives.count() == 1
    window.scan_selected()
    wait(window)

    # what is left of the library
    assert window.title.text() == "The library on SUNSET is damaged"
    assert "18 tracks and 4 playlists" in window.summary.text() and "8 of them" in window.summary.text()
    assert window.model.rowCount() == 18
    window.tree.setCurrentItem(find(window, "Peak time"))
    assert [cell(window, n, 2) for n in range(5)] == F.TITLES[6:11]
    window.table.sortByColumn(2, Qt.SortOrder.AscendingOrder)
    assert [cell(window, n, 2) for n in range(5)] == sorted(F.TITLES[6:11])
    window.search.setText("glass")
    assert window.model.rowCount() == 1 and window.list_count.text() == "1 found"
    window.search.clear()
    window.tree.setCurrentItem(find(window, "Warm up"))
    assert [cell(window, n, 1) for n in range(6)] == list("123456")

    # everything can be unticked and ticked at once
    buttons = {b.text(): b for b in window.findChildren(QPushButton)}
    everything = window.selection.text()
    buttons["Clear all"].click()
    wait(window, lambda: window.selection.text() == "Nothing is ticked")
    assert not window.copy_button.isEnabled() and window.chosen() == (set(), False, False)
    find(window, "Closing").setCheckState(0, Qt.CheckState.Checked)
    wait(window, lambda: window.selection.text().startswith("1 playlist, "))
    buttons["Select all"].click()
    wait(window, lambda: window.selection.text() == everything)
    assert window.copy_button.isEnabled()

    # copy one folder of playlists
    find(window, "Wedding").setCheckState(0, Qt.CheckState.Unchecked)
    find(window, "In no playlist").setCheckState(0, Qt.CheckState.Unchecked)
    wait(window, lambda: window.selection.text().startswith("3 playlists, 14 files"))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path / "SUNSET"))
    window.copy()
    assert window.messages.pop() == "Choose another place" and not window.busy
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    window.copy()
    wait(window)
    copied = tmp_path / "SUNSET rescued"
    assert len(list(copied.rglob("*.mp3"))) == 14 and (copied / export.XML).is_file()
    assert window.notice_text.text().startswith("14 files and the playlists")

    # playlists only
    file = tmp_path / "playlists.xml"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(file), ""))
    window.save_xml()
    wait(window)
    assert "Warm up" in file.read_text(encoding="utf-8") and window.messages.pop() == "Playlists saved"

    # repair
    window.repair()
    wait(window)
    wait(window)
    assert window.messages == ["Repair the library on SUNSET?"]
    assert window.title.text() == "The library on SUNSET is in order"
    assert window.repair_button.isHidden() and "Repaired" in window.notice_text.text()
    assert len(list((tmp_path / "Documents").rglob("export.pdb"))) == 1

    window.leave()
    assert window.pages.currentIndex() == 0


def test_failure_is_shown(window, tmp_path, monkeypatch):
    threads = []
    monkeypatch.setattr(window, "tell", lambda *_: threads.append(QThread.currentThread()))
    window.open(tmp_path / "unplugged")
    wait(window)
    assert threads == [QApplication.instance().thread()]        # never touch widgets from the worker
    monkeypatch.undo()
    monkeypatch.setattr(ui.Sheet, "exec", lambda sheet: window.messages.append(sheet.findChildren(ui.QLabel)[0].text()))
    window.open(tmp_path / "unplugged")
    wait(window)
    assert window.messages == ["The drive could not be scanned"] and window.pages.currentIndex() == 0
