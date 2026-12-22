"""The main window: choose a drive, look at what is left, then copy, save or repair."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QSize, QStandardPaths, QStorageInfo, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QProgressBar, QSplitter, QStackedWidget, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from . import APP_NAME, export, library, repair, theme
from .library import count, megabytes
from .widgets import Footer, Legend, LibraryMap, Sheet, TrackModel, TrackTable, button, label

ALL, RECOVERED, LOOSE, UNLISTED = -1, -2, -3, -4        # rows of the tree that are not playlists
IDENT = Qt.ItemDataRole.UserRole
GAP = 24
IMPORT_STEPS = (
    "In rekordbox open Preferences, Advanced, Database. Under rekordbox xml set Imported Library to "
    "this file.\n"
    "In Preferences, View, Layout tick rekordbox xml. It then shows up in the tree on the left.\n"
    "Right-click a playlist or folder there and choose Import Playlist. Then export the playlists to an "
    "empty, freshly formatted USB drive.")


class Worker(QThread):
    step = Signal(float, float, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, job, parent):
        super().__init__(parent)
        self.job, self.last = job, 0.0

    def report(self, done: float, total: float, text: str) -> None:
        if time.monotonic() - self.last > 0.08:
            self.last = time.monotonic()
            self.step.emit(done, total, text)

    def run(self):
        try:
            self.done.emit(self.job(self))
        except Exception as error:      # shown to the user
            self.failed.emit(str(error) or type(error).__name__)


def mounted() -> list:
    """Local drives, without waking them up or asking the network."""
    if sys.platform == "win32":
        import ctypes
        kernel = ctypes.windll.kernel32
        present = kernel.GetLogicalDrives()
        roots = [f"{chr(65 + n)}:\\" for n in range(26) if present >> n & 1]
        return [Path(r) for r in roots if kernel.GetDriveTypeW(r) in (2, 3)]
    user = os.environ.get("USER", "")
    bases = [Path(p) for p in ("/Volumes", f"/media/{user}", f"/run/media/{user}")]
    return sorted(p for base in bases if base.is_dir() for p in base.iterdir())


@contextmanager
def awake():
    """Keep the computer from going to sleep while a long copy runs."""
    helper = None
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)      # until further notice, system
    elif sys.platform == "darwin":
        helper = subprocess.Popen(["/usr/bin/caffeinate", "-i"])
    try:
        yield
    finally:
        if sys.platform == "win32":
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        elif helper:
            helper.terminate()


def drive_name(root: Path) -> str:
    return QStorageInfo(str(root)).name() if root.parent == root or root.is_mount() else root.name


def find_drives(roots: list) -> list:
    """(path, name, size, free space) of every drive with a rekordbox or Contents folder."""
    found = []
    for root in roots:
        try:
            if library.looks_like_drive(root):
                usage = shutil.disk_usage(root)
                found.append((root, drive_name(root) or str(root), usage.total, usage.free))
        except OSError:
            continue
    return found


def time_left(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute left"
    if minutes < 60:
        return f"about {minutes} min left"
    return f"about {minutes // 60} h {minutes % 60} min left"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.lib = self.report = self.worker = self.finder = self.root = None
        self.known_mounts, self.looks, self.found = None, 0, None
        self.name, self.after_scan = "", None
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(960, 640)
        self.resize(QSize(1240, 840).boundedTo(self.screen().availableSize() - QSize(24, 48)))

        self.pages, self.bottom = QStackedWidget(), QStackedWidget()
        self.pages.addWidget(self._start_page())
        self.pages.addWidget(self._library_page())
        for bar in (QWidget(), self._action_bar(), self._busy_bar()):
            self.bottom.addWidget(bar)
        self.bottom.setFixedHeight(56)
        central = QWidget()
        column = QVBoxLayout(central)
        column.setContentsMargins(GAP, 16, GAP, 8)
        column.setSpacing(0)
        column.addWidget(self.pages, 1)
        column.addWidget(self.bottom)
        column.addWidget(Footer())
        self.setCentralWidget(central)

        QShortcut(QKeySequence.StandardKey.Find, self, lambda: self.search.setFocus())
        QShortcut(QKeySequence.StandardKey.Refresh, self, self.refresh)
        self.poll = QTimer(self, interval=1500)
        self.poll.timeout.connect(self.look_for_drives)
        self.poll.start()
        self.look_for_drives()

    # --- building the window --------------------------------------------------------------

    def _start_page(self) -> QWidget:
        page, block = QWidget(), QWidget()
        block.setFixedWidth(600)
        column = QVBoxLayout(block)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(theme.pixmap("logo", size=64, scale=3))
        column.addWidget(logo)
        column.addSpacing(16)
        column.addWidget(label("Rescue the music from a damaged USB drive", "title"))
        column.addWidget(label("Choose the drive with the broken rekordbox library. "
                               "Scanning reads it and changes nothing", "second"))
        column.addSpacing(16)
        self.drives = QListWidget()
        self.drives.setAccessibleName("Drives with a rekordbox library")
        self.drives.itemActivated.connect(lambda _: self.scan_selected())
        self.drives.itemSelectionChanged.connect(self._drive_selected)
        column.addWidget(self.drives)
        column.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.scan_button = button("Scan drive", self.scan_selected, primary=True)
        self.folder_button = button("Choose a folder…", self.browse)
        row.addWidget(self.scan_button)
        row.addWidget(self.folder_button)
        row.addStretch(1)
        column.addLayout(row)
        column.addSpacing(16)
        column.addWidget(label("Keep rekordbox closed. If it offers to delete the library, decline "
                               "until the music is copied", "muted"))
        outer = QGridLayout(page)
        outer.setRowStretch(0, 2)
        outer.setRowStretch(2, 3)
        outer.addWidget(block, 1, 0, Qt.AlignmentFlag.AlignHCenter)
        return page

    def _library_page(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)

        row = QHBoxLayout()
        row.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(theme.pixmap("logo", size=28, scale=3))
        row.addWidget(logo)
        row.addWidget(label(APP_NAME, "name"))
        row.addStretch(1)
        self.place = label("", "muted")
        row.addWidget(self.place)
        self.other_button = button("Other drive", self.leave)
        row.addWidget(self.other_button)
        column.addLayout(row)
        column.addSpacing(12)

        self.map, self.legend = LibraryMap(), Legend()
        column.addWidget(self.map)
        column.addSpacing(8)
        column.addWidget(self.legend)
        column.addSpacing(20)

        status = QHBoxLayout()
        status.setSpacing(40)
        left = QVBoxLayout()
        left.setSpacing(4)
        self.title, self.summary = label("", "title"), label("", "second", wrap=True)
        left.addWidget(self.title)
        left.addWidget(self.summary)
        left.addSpacing(12)
        fix = QHBoxLayout()
        fix.setSpacing(12)
        self.repair_button = button("Repair library…", self.repair)
        self.advice = label("", "muted", wrap=True)
        fix.addWidget(self.repair_button)
        fix.addWidget(self.advice, 1)
        left.addLayout(fix)
        left.addStretch(1)
        status.addLayout(left, 5)
        self.findings = QGridLayout()
        self.findings.setHorizontalSpacing(8)
        self.findings.setVerticalSpacing(4)
        right = QVBoxLayout()
        right.addLayout(self.findings)
        right.addStretch(1)
        status.addLayout(right, 6)
        column.addLayout(status)
        column.addSpacing(20)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(20)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setUniformRowHeights(True)
        self.tree.setMinimumWidth(240)
        self.tree.setAccessibleName("Playlists")
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(lambda *_: self.open_list())
        self.tree.itemChanged.connect(lambda *_: self.tally.start())
        ticks = QHBoxLayout()
        ticks.setSpacing(8)
        for text, on, tip in (("Select all", True, "Ticks every playlist"),
                              ("Clear all", False, "Unticks every playlist, nothing is deleted")):
            everything = button(text, lambda on=on: self.tick_all(on))
            everything.setToolTip(tip)
            ticks.addWidget(everything)
        ticks.addStretch(1)
        browser = QWidget()
        lists = QVBoxLayout(browser)
        lists.setContentsMargins(0, 0, 0, 0)
        lists.setSpacing(8)
        lists.addLayout(ticks)
        lists.addWidget(self.tree)

        self.list_name, self.list_count = label("", "name"), label("", "muted")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(260)
        self.search.addAction(theme.icon("search", theme.MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(lambda _: self.show_tracks())
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(self.list_name)
        head.addWidget(self.list_count)
        head.addStretch(1)
        head.addWidget(self.search)
        self.model = TrackModel()
        self.table = TrackTable(self.model)
        side = QWidget()
        tracks = QVBoxLayout(side)
        tracks.setContentsMargins(8, 0, 0, 0)
        tracks.setSpacing(8)
        tracks.addLayout(head)
        tracks.addWidget(self.table)
        split = QSplitter()
        split.setHandleWidth(8)
        split.setChildrenCollapsible(False)
        split.addWidget(browser)
        split.addWidget(side)
        split.setSizes([300, 892])
        split.setStretchFactor(1, 1)
        column.addWidget(split, 1)

        self.notice = QWidget()
        row = QHBoxLayout(self.notice)
        row.setContentsMargins(0, 12, 0, 0)
        row.setSpacing(12)
        self.notice_text = label("", "", wrap=True)
        self.notice_button = button("Open folder", self.open_result)
        row.addWidget(self.notice_text, 1)
        row.addWidget(self.notice_button)
        self.notice.hide()
        column.addWidget(self.notice)
        return page

    def _action_bar(self) -> QWidget:
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 8, 0, 8)
        row.setSpacing(12)
        self.numbering, self.share = QCheckBox("Number the files"), QCheckBox("Store repeats once")
        self.numbering.setToolTip("Puts the position in the playlist in front of every file name")
        self.share.setToolTip("A track that is in several playlists shows up in every folder\n"
                              "but takes space only once, if the disk supports it")
        for box in (self.numbering, self.share):
            box.setChecked(True)
            row.addWidget(box)
        self.selection = label("", "muted")
        self.xml_button = button("Save rekordbox XML…", self.save_xml)
        self.copy_button = button("Copy to folders…", self.copy, primary=True)
        row.addStretch(1)
        row.addWidget(self.selection)
        row.addWidget(self.xml_button)
        row.addWidget(self.copy_button)
        self.tally = QTimer(self, interval=0, singleShot=True)
        self.tally.timeout.connect(self.show_selection)
        self.share.toggled.connect(lambda _: self.tally.start())
        return bar

    def _busy_bar(self) -> QWidget:
        bar = QWidget()
        column = QVBoxLayout(bar)
        column.setContentsMargins(0, 8, 0, 8)
        column.setSpacing(4)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        row = QHBoxLayout()
        self.busy_text = label("", "second")
        self.stop_button = button("Stop", lambda: self.worker.requestInterruption())
        row.addWidget(self.busy_text, 1)
        row.addWidget(self.stop_button)
        column.addWidget(self.progress)
        column.addLayout(row)
        return bar

    # --- choosing a drive -----------------------------------------------------------------

    def look_for_drives(self):
        if self.pages.currentIndex() or self.finder and self.finder.isRunning():
            return
        now = mounted()
        if now != self.known_mounts:
            self.known_mounts, self.looks = now, 4      # a new drive can need a few seconds
        if not self.looks:
            return
        self.looks -= 1
        self.finder = Worker(lambda _: find_drives(now), self)
        self.finder.done.connect(self.show_drives)
        self.finder.start()

    def refresh(self):
        if self.busy:
            return
        if self.lib:
            self.scan()
        else:
            self.known_mounts = None

    def show_drives(self, drives: list):
        if drives == self.found:
            return
        self.found = drives
        self.drives.clear()
        for path, name, size, free in drives:
            item = QListWidgetItem(self.drives)
            item.setData(IDENT, str(path))
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{name}, {path}")
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(12, 0, 12, 0)
            row.setSpacing(12)
            picture = QLabel()
            picture.setPixmap(theme.pixmap("drive", scale=3))
            row.addWidget(picture)
            row.addWidget(label(name if name == str(path) else f"{name} ({str(path).rstrip(os.sep)})"))
            row.addStretch(1)
            row.addWidget(label(f"{megabytes(size)}, {megabytes(free)} free", "second"))
            item.setSizeHint(QSize(0, 48))
            self.drives.setItemWidget(item, line)
        self.drives.setFixedHeight(10 + 48 * min(4, max(1, len(drives))))
        if drives:
            self.drives.setCurrentRow(0)
        else:
            item = QListWidgetItem("No rekordbox drive found. Plug it in and it shows up here")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setForeground(QColor(theme.MUTED))
            self.drives.addItem(item)
        self._drive_selected()

    def _drive_selected(self):
        self.scan_button.setEnabled(bool(self.drives.selectedItems()))

    def scan_selected(self):
        items = self.drives.selectedItems()
        if items and not self.busy:
            self.open(Path(items[0].data(IDENT)))

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose the drive or a copy of it")
        if not folder:
            return
        path = Path(os.path.normpath(folder))
        if path.name.casefold() in ("pioneer", "contents"):
            path = path.parent
        if library.looks_like_drive(path):
            self.open(path)
        else:
            self.tell("This is not a rekordbox drive", "Choose the folder that contains PIONEER or Contents. "
                      "On a USB drive that is the drive itself.")

    def leave(self):
        self.lib = self.report = None
        self.known_mounts = None
        self.pages.setCurrentIndex(0)
        self.bottom.setCurrentIndex(0)
        self.look_for_drives()

    # --- scanning -------------------------------------------------------------------------

    def open(self, root: Path):
        name = drive_name(root) or str(root)
        self.root, self.name = root, name if len(name) <= 32 else name[:31] + "…"
        self.scan()

    def scan(self):
        root = self.root

        def job(worker):
            lib = library.load(root, lambda text: worker.step.emit(0, 0, text))
            worker.step.emit(0, 0, "Checking the library")
            return lib, repair.examine(lib)

        self.run(job, self.loaded, "The drive could not be scanned")

    def loaded(self, result):
        self.lib, self.report = result
        lib, report = result
        lists, back = len(lib.playlists), sum(t.recovered for t in lib.tracks.values())
        self.place.setText(self.fontMetrics().elidedText(str(self.root), Qt.TextElideMode.ElideMiddle, 480))
        self.place.setToolTip(str(self.root))
        self.map.show_library(lib.db)
        self.fit()

        if not lib.sources:
            self.title.setText(f"Nothing readable is left on {self.name}")
        elif report.damaged:
            self.title.setText(f"The library on {self.name} is damaged")
        elif report.findings:
            self.title.setText(f"The library on {self.name} can be read")
        else:
            self.title.setText(f"The library on {self.name} is in order")
        found = f"{count(len(lib.tracks), 'track')} and {count(lists, 'playlist')} can be read"
        if back and lib.db.rows:
            found += f". {back:,} of them {'was' if back == 1 else 'were'} missing from the library"
        self.summary.setText(found)
        self.repair_button.setVisible(bool(report.fixed))
        if report.refused:
            self.advice.setText(f"It cannot be repaired in place. {report.refused}. "
                                "Copy the music and export it to an empty drive from rekordbox")
        elif report.fixed:
            self.advice.setText("Copy the music to your computer before you repair")
        else:
            self.advice.setText("")
        self.show_findings(report.findings)
        self.fill_tree()
        self.pages.setCurrentIndex(1)
        self.bottom.setCurrentIndex(1)
        self.tree.setFocus()
        self.notice.hide()
        if self.after_scan:
            self.show_result(*self.after_scan)
            self.after_scan = None

    def fit(self):
        """Short windows get a lower map without its legend, so the playlists keep their room."""
        short, shown = self.height() < 720, bool(self.lib and self.lib.data)
        self.map.setFixedHeight(60 if short else 92)
        self.map.setVisible(shown)
        self.legend.setVisible(shown and not short)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def show_findings(self, findings: list):
        while self.findings.count():
            self.findings.takeAt(0).widget().deleteLater()
        rows = (len(findings) + 1) // 2 if len(findings) > 4 else 4
        for number, finding in enumerate(findings):
            column, row = divmod(number, rows)
            mark = QLabel()
            mark.setFixedSize(16, 20)
            if finding.serious:
                mark.setPixmap(theme.pixmap("cue", theme.DAMAGE, scale=3))
                mark.setToolTip("Damage")
            text = label(finding.text, "" if finding.serious else "second", wrap=True)
            text.setMinimumHeight(20)
            self.findings.addWidget(mark, row, 2 * column, Qt.AlignmentFlag.AlignTop)
            self.findings.addWidget(text, row, 2 * column + 1, Qt.AlignmentFlag.AlignTop)
            self.findings.setColumnStretch(2 * column + 1, 1)

    # --- the browser ----------------------------------------------------------------------

    def fill_tree(self):
        lib = self.lib
        self.tree.blockSignals(True)
        self.tree.clear()

        def item(parent, name, number, ident, picture, tick=True):
            node = QTreeWidgetItem(parent, [name, f"{number:,}"])
            node.setData(0, IDENT, ident)
            node.setIcon(0, picture)
            node.setToolTip(0, name)
            node.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            node.setForeground(1, QColor(theme.MUTED))
            if tick:
                node.setFlags(node.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                node.setCheckState(0, Qt.CheckState.Checked)
            return node

        folder, playlist, tracks = (theme.icon(n) for n in ("folder", "playlist", "tracks"))
        item(self.tree, "All tracks", len(lib.tracks), ALL, tracks, tick=False)
        back = sum(t.recovered for t in lib.tracks.values())
        if back:
            item(self.tree, "Missing from the library", back, RECOVERED,
                 theme.icon("cue", theme.DAMAGE), tick=False)

        def walk(parent, ident):
            total = 0
            for node in lib.children(ident):
                child = item(parent, node.name, len(node.tracks), node.id, folder if node.folder else playlist)
                number = walk(child, node.id) if node.folder else len(node.tracks)
                child.setText(1, f"{number:,}")
                total += number
            return total

        walk(self.tree.invisibleRootItem(), 0)
        if lib.loose:
            item(self.tree, "In no playlist", len(lib.loose), LOOSE, tracks)
        if lib.unlisted:
            item(self.tree, "Files outside the library", len(lib.unlisted), UNLISTED, tracks)
        if len(lib.nodes) <= 40:
            self.tree.expandAll()
        self.tree.blockSignals(False)
        self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.show_tracks()
        self.show_selection()

    def rows(self, ident: int) -> list:
        lib = self.lib
        if ident in lib.nodes and not lib.nodes[ident].folder:
            node = lib.nodes[ident]
            tracks, gone = iter(node.tracks), dict(node.gone)
            return [(p, None, gone[p]) if p in gone else (p, lib.tracks[next(tracks)], "")
                    for p in range(1, len(node.tracks) + len(gone) + 1)]
        if ident == RECOVERED:
            found = [t for t in lib.tracks.values() if t.recovered]
        elif ident in (LOOSE, UNLISTED):
            found = lib.loose if ident == LOOSE else lib.unlisted
        elif ident == ALL:
            found = lib.tracks.values()
        else:
            inside, stack = {}, [ident]
            while stack:
                for node in lib.children(stack.pop(0)):
                    stack += [node.id] if node.folder else []
                    inside.update(dict.fromkeys(node.tracks))
            found = [lib.tracks[t] for t in inside]
        return [(p, t, "") for p, t in enumerate(found, 1)]

    def open_list(self):
        self.table.playlist_order()
        self.show_tracks()

    def show_tracks(self):
        item = self.tree.currentItem()
        if self.lib is None or item is None:
            return
        rows = self.rows(item.data(0, IDENT))
        self.list_name.setText(self.fontMetrics().elidedText(item.text(0), Qt.TextElideMode.ElideRight, 320))
        wanted = self.search.text().casefold().split()
        if wanted:
            rows = [r for r in rows if all(w in (f"{r[1].title} {r[1].artist} {r[1].album} {r[1].path}"
                                                 if r[1] else r[2]).casefold() for w in wanted)]
            self.list_count.setText(f"{len(rows):,} found")
        else:
            gone = sum(r[1] is None for r in rows)
            self.list_count.setText(count(len(rows) - gone, "track") + (f", {gone:,} gone" if gone else ""))
        self.model.show(rows)
        header = self.table.horizontalHeader()
        if header.sortIndicatorSection() != 1 or header.sortIndicatorOrder() != Qt.SortOrder.AscendingOrder:
            self.table.sortByColumn(header.sortIndicatorSection(), header.sortIndicatorOrder())
        self.table.scrollToTop()

    def tick_all(self, on: bool):
        """Tick or untick every playlist. A folder passes it on to everything inside."""
        for n in range(self.tree.topLevelItemCount()):
            node = self.tree.topLevelItem(n)
            if node.data(0, IDENT) not in (ALL, RECOVERED):
                node.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def chosen(self) -> tuple[set, bool, bool]:
        """(ids of ticked playlists, tracks in no playlist, files outside the library)"""
        ids = set()
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            node = stack.pop()
            stack += [node.child(i) for i in range(node.childCount())]
            ident = node.data(0, IDENT)
            if ident not in (ALL, RECOVERED) and node.checkState(0) != Qt.CheckState.Unchecked:
                ids.add(ident)
        return ids, LOOSE in ids, UNLISTED in ids

    def groups(self) -> list:
        return export.plan(self.lib, *self.chosen())

    def show_selection(self):
        if self.lib is None:
            return
        groups = self.groups()
        tracks = [t for g in groups for t in g.tracks if t.file]
        size = sum(t.size for t in ({t.file: t for t in tracks}.values() if self.share.isChecked() else tracks))
        lists = sum(g.node > 0 for g in groups)
        self.selection.setText(f"{count(lists, 'playlist')}, {count(len(tracks), 'file')}, {megabytes(size)}"
                               if tracks else "Nothing is ticked")
        self.copy_button.setEnabled(bool(tracks))
        self.xml_button.setEnabled(bool(self.lib.tracks))

    # --- running a job --------------------------------------------------------------------

    @property
    def busy(self) -> bool:
        return self.worker is not None

    def run(self, job, finished, trouble: str, stoppable: bool = False):
        """Run the job in the background, then call finished. `trouble` is the title of an error."""
        self.worker = Worker(job, self)
        self.worker.finished.connect(self.worker.deleteLater)
        started = time.monotonic()

        def step(done, total, text):
            self.progress.setRange(0, 1000 if total else 0)
            if total:
                self.progress.setValue(int(1000 * done / total))
                spent = time.monotonic() - started
                if done > 1e8 and spent > 4:
                    text = f"{time_left(spent * (total - done) / done)}, {text}"
                if total > 1e6:
                    text = f"{megabytes(done)} of {megabytes(total)}, {text}"
            self.busy_text.setText(self.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideRight, self.busy_text.width()))

        def end(handler, value):
            self.worker = None
            self._enable(True)
            self.bottom.setCurrentIndex(1 if self.pages.currentIndex() else 0)
            handler(value)

        self.worker.step.connect(step)
        self.worker.done.connect(lambda value: end(finished, value))
        self.worker.failed.connect(lambda text: end(lambda t: self.tell(trouble, t), text))
        self._enable(False)
        self.stop_button.setVisible(stoppable)
        self.bottom.setCurrentIndex(2)
        step(0, 0, "")
        self.worker.start()

    def _enable(self, on: bool):
        for widget in (self.drives, self.folder_button, self.repair_button, self.other_button):
            widget.setEnabled(on)
        self.scan_button.setEnabled(on and bool(self.drives.selectedItems()))
        self.scan_button.setText("Scan drive" if on else "Scanning")

    def tell(self, title: str, text: str):
        Sheet(self, title, text).exec()

    def show_result(self, text: str, folder: Path | None = None):
        self.result = folder
        self.notice_text.setText(text)
        self.notice_button.setVisible(folder is not None)
        self.notice.show()

    def open_result(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.result)))

    def on_drive(self, path: Path) -> bool:
        return path.resolve().is_relative_to(self.root.resolve())

    # --- copy, XML, repair ----------------------------------------------------------------

    def copy(self):
        folder = QFileDialog.getExistingDirectory(self, "Copy the playlists to")
        if not folder:
            return
        if self.on_drive(Path(folder)):
            self.tell("Choose another place", "The copy has to go to your computer or to another drive, "
                      "not back to the damaged one.")
            return
        name = export.safe_name(f"{self.name.rstrip(':' + os.sep)} rescued")
        target = Path(folder) if Path(folder).name == name else Path(folder) / name
        lib, groups, (ids, _, _) = self.lib, self.groups(), self.chosen()
        numbering, share = self.numbering.isChecked(), self.share.isChecked()

        def job(worker):
            with awake():
                result = export.copy(lib, groups, target, numbering, share, worker.report,
                                     worker.isInterruptionRequested)
                if not result.cancelled:
                    export.write_xml(lib, target / export.XML, result.locations, ids, lambda done, total, _:
                                     worker.report(done, total, "Saving cue points and grids"))
            return result, export.write_report(lib, groups, result, target)

        def finished(value):
            result, report = value
            ready = result.copied + result.linked + result.skipped
            if result.cancelled:
                text = f"Stopped, {count(ready, 'file')} are ready. Copy to the same place again to continue"
            else:
                text = f"{count(ready, 'file')} and the playlists as rekordbox XML are in {target}"
            if result.failed:
                text += f". {count(len(result.failed), 'file')} could not be copied"
            if report:
                text += f". See {report.name} for what is missing"
            self.show_result(text, target)

        self.run(job, finished, "The copy is not complete", stoppable=True)

    def save_xml(self):
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        name = export.safe_name(f"{self.name.rstrip(':' + os.sep)} playlists.xml")
        file, _ = QFileDialog.getSaveFileName(self, "Save rekordbox XML", str(Path(documents) / name),
                                              "rekordbox XML (*.xml)")
        if not file:
            return
        if self.on_drive(Path(file)):
            self.tell("Choose another place", "Save the file on your computer, not on the damaged drive.")
            return
        lib, (ids, _, _) = self.lib, self.chosen()

        def finished(number):
            self.show_result(f"{count(number, 'track')} saved to {file}", Path(file).parent)
            Sheet(self, "Playlists saved", "The file points at the music on the USB drive, so keep it "
                  "plugged in while you import.\n" + IMPORT_STEPS).exec()

        self.run(lambda worker: export.write_xml(lib, Path(file), None, ids, worker.report), finished,
                 "The playlists were not saved")

    def repair(self):
        report, lib = self.report, self.lib
        lines = ["Crate Rescue writes a corrected export.pdb to the drive. It then lists the tracks and "
                 "playlists as you see them here.",
                 "The old library is saved to your Documents folder first.",
                 "A repaired drive has not been tried on a player yet. Copy your music off the drive "
                 "first, close rekordbox, and test the drive before a gig."]
        if report.leftover:
            lines.insert(1, f"{count(report.leftover, 'track')} that only exportLibrary.db knows cannot be "
                            "added. Use the rekordbox XML for them.")
        if Sheet(self, f"Repair the library on {self.name}?", "\n".join(lines), "Repair library",
                 "Cancel").exec() != QDialog.DialogCode.Accepted:
            return
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        backups = Path(documents) / f"{APP_NAME} backups"

        def job(worker):
            worker.step.emit(0, 0, "Saving the old library and writing the repaired one")
            return repair.apply(lib, report.fixed, backups)

        def finished(backup):
            self.after_scan = ("Repaired. Eject the drive before you unplug it. "
                               f"The old library is in {backup}", backup)
            self.scan()

        self.run(job, finished, "The library was not repaired")

    def closeEvent(self, event):
        self.hide()
        for worker in (self.worker, self.finder):
            if worker and worker.isRunning():
                worker.requestInterruption()
                worker.wait()               # never leave the library half written
        event.accept()


def main() -> int:
    """Open the window. A drive or folder can be given on the command line.

    With --check the program closes after the scan. Exit code 0 then means that it could read
    both libraries on the drive, which the build uses to test the finished app.
    """
    drives = [Path(a) for a in sys.argv[1:] if library.looks_like_drive(Path(a))]
    if sys.platform == "win32":         # own taskbar icon when started with Python
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("dejvold.crate-rescue")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    theme.apply(app)
    window = MainWindow()
    window.show()
    if drives:
        window.open(drives[0])
        if "--check" in sys.argv:
            window.worker.finished.connect(lambda: app.exit(not (window.lib and len(window.lib.sources) == 2)))
    return app.exec()
