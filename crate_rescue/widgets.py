"""The parts of the window that draw or list something."""
from __future__ import annotations

import math
from datetime import date

from PySide6.QtCore import (QAbstractTableModel, QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QUrl,
                            QVariantAnimation)
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTableView, QToolTip, QVBoxLayout, QWidget)

from . import APP_NAME, __version__, theme
from . import pdb as P

LINKS = (("Instagram", "https://www.instagram.com/david.babjarcik/"),
         ("Discord", "https://discord.com/users/521259942204932096"),
         ("LinkedIn", "https://www.linkedin.com/in/d%C3%A1vid-babjar%C4%8D%C3%ADk-45814a387/"),
         ("GitHub", "https://github.com/davidbabjarcik"))


def label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    result = QLabel(text)
    result.setObjectName(name)
    result.setWordWrap(wrap)
    result.setTextFormat(Qt.TextFormat.PlainText)
    return result


def button(text: str, action, primary: bool = False) -> QPushButton:
    result = QPushButton(text)
    result.setCursor(Qt.CursorShape.PointingHandCursor)
    result.clicked.connect(lambda: action())
    if primary:
        result.setObjectName("primary")
    return result


class LibraryMap(QWidget):
    """export.pdb drawn like a track on a deck.

    Every bar stands for a few neighbouring pages of the file. Its height shows how many rows
    they hold, red bars are damaged pages and a cue triangle marks every damaged place.
    """
    STEP, BAR, TOP = 3, 2, 12
    COLORS = (theme.WHITE, "#969696", "#565656", theme.DAMAGE)
    LEGEND = ("Tracks", "Playlists", "Artists, albums and the rest", "Damaged")

    def __init__(self):
        super().__init__()
        self.setFixedHeight(92)
        self.setMouseTracking(True)
        self.pages, self.name = [], ""
        self.reveal = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=480)
        self.reveal.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.reveal.valueChanged.connect(lambda _: self.update())

    def show_library(self, db: P.Pdb) -> None:
        """Prepare one (kind, rows, description) per page of the file."""
        lost = {n for pages in db.lost_pages.values() for n in pages}
        garbage = set(db.unreadable)
        self.pages = []
        for number in range(1, db.page_count):
            page = db.pages.get(number)
            if number in garbage:
                self.pages.append((3, 60, "overwritten with garbage"))
            elif page is None or page.is_index:
                self.pages.append((2, 0, "no rows"))
            else:
                kind = 0 if page.table == P.TRACKS else 1 if page.table in (P.PLAYLISTS, P.ENTRIES) else 2
                name = P.NAMES.get(page.table, "settings")
                if number in lost:
                    self.pages.append((3, page.live, f"{name}, cut out of the list"))
                elif page.impossible:
                    self.pages.append((3, 8, f"{name}, impossible row counter"))
                else:
                    self.pages.append((kind, page.live, name))
        damaged = sum(p[0] == 3 for p in self.pages)
        self.setAccessibleName(f"Map of export.pdb, {damaged} of {len(self.pages)} pages are damaged")
        self.reveal.start()

    def _span(self, bar: int) -> tuple[int, int]:
        bars = max(1, self.width() // self.STEP)
        first = bar * len(self.pages) // bars
        return first, max(first + 1, (bar + 1) * len(self.pages) // bars)

    def paintEvent(self, _event):
        painter = QPainter(self)
        middle = (self.TOP + self.height()) / 2
        painter.fillRect(QRectF(0, middle, self.width(), 1), QColor("#3a3a3a"))
        if not self.pages:
            return
        painter.setPen(Qt.PenStyle.NoPen)
        room = (self.height() - self.TOP) / 2
        top = math.log2(2 + max(rows for _, rows, _ in self.pages))
        bars = self.width() // self.STEP
        shown = int(bars * (self.reveal.currentValue() if self.reveal.state() else 1))
        cues, previous = [], -99
        for bar in range(shown):
            first, last = self._span(bar)
            kind, rows, _ = max(self.pages[first:last], key=lambda p: (p[0] == 3, p[1]))
            height = max(1.0, room * math.log2(1 + rows) / top)
            painter.fillRect(QRectF(bar * self.STEP, middle - height, self.BAR, 2 * height),
                             QColor(self.COLORS[kind]))
            if kind == 3:
                if bar - previous > 4:
                    cues.append(bar)
                previous = bar
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(theme.DAMAGE))
        for bar in cues:
            x = bar * self.STEP + 1
            painter.drawPolygon(QPolygonF([QPointF(x - 5, 0), QPointF(x + 5, 0), QPointF(x, 7)]))

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and self.pages:
            first, last = self._span(min(event.pos().x(), self.width() - 1) // self.STEP)
            _, rows, text = max(self.pages[first:last], key=lambda p: (p[0] == 3, p[1]))
            pages = f"Page {first + 1:,}" if last - first == 1 else f"Pages {first + 1:,} to {last:,}"
            QToolTip.showText(event.globalPos(), f"{pages} of {len(self.pages):,}\n{text.capitalize()}, "
                                                 f"up to {rows:,} rows on a page", self)
            return True
        return super().event(event)


class Legend(QWidget):
    """What the colours of the map mean."""

    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(label("export.pdb, page by page", "muted"))
        row.addStretch(1)
        for color, text in zip(LibraryMap.COLORS, LibraryMap.LEGEND):
            swatch = QLabel()
            swatch.setFixedSize(8, 8)
            swatch.setStyleSheet(f"background: {color}; border-radius: 2px;")
            row.addSpacing(8)
            row.addWidget(swatch)
            row.addWidget(label(text, "muted"))


class TrackModel(QAbstractTableModel):
    """Rows are (position, Track or None, name of a track that is gone)."""
    COLUMNS = ("", "#", "Title", "Artist", "Key", "BPM", "Time", "File on the drive")
    NUMBERS = (1, 5, 6)

    def __init__(self):
        super().__init__()
        self.rows = []

    def show(self, rows: list) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=None):
        return 0 if parent and parent.isValid() else len(self.rows)

    def columnCount(self, parent=None):
        return len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return self.COLUMNS[section]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                side = Qt.AlignmentFlag.AlignRight if section in self.NUMBERS else Qt.AlignmentFlag.AlignLeft
                return side | Qt.AlignmentFlag.AlignVCenter
        return None

    def value(self, row, column):
        position, track, gone = row
        if track is None:
            return ("", position, gone, "", "", 0, 0, "No longer on the drive")[column]
        return ("", position, track.title, track.artist, track.key, track.bpm, track.duration,
                track.path.rsplit("/", 1)[-1] if track.file else "Audio file is missing")[column]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row, column = self.rows[index.row()], index.column()
        track = row[1]
        if role == Qt.ItemDataRole.DisplayRole:
            value = self.value(row, column)
            if column == 5:
                return f"{value:.1f}" if value else ""
            if column == 6:
                return f"{value // 60}:{value % 60:02d}" if value else ""
            return str(value)
        if role == Qt.ItemDataRole.ForegroundRole:
            if track is None or track.file is None:
                return QColor(theme.MUTED)
            return QColor(theme.TEXT if column == 2 else theme.SECOND)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in self.NUMBERS:
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        if role == Qt.ItemDataRole.DecorationRole and column == 0 and track and track.recovered:
            return theme.icon("cue", theme.DAMAGE)
        if role == Qt.ItemDataRole.ToolTipRole and track:
            if column == 0 and track.recovered:
                return "Was missing from the library, brought back"
            if track.short:
                return f"{track.path}\nSmaller than the library says, possibly cut short"
            return track.path if column == 7 else None
        return None

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        def key(row):
            if column == 0:
                return not (row[1] and row[1].recovered)
            value = self.value(row, column)
            return value.casefold() if isinstance(value, str) else value
        self.layoutAboutToBeChanged.emit()
        self.rows.sort(key=key, reverse=order == Qt.SortOrder.DescendingOrder)
        self.layoutChanged.emit()


class TrackTable(QTableView):
    """The title gets the most room. In a narrow window the file name makes way for it."""
    MARK, NUMBER, TITLE, ARTIST, KEY, BPM, TIME, FILE = range(8)
    FIXED = {MARK: 32, NUMBER: 56, KEY: 64, BPM: 64, TIME: 64}

    def __init__(self, model: TrackModel):
        super().__init__()
        self.setModel(model)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setSortingEnabled(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("Tracks")
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(30)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.playlist_order()

    def playlist_order(self) -> None:
        self.horizontalHeader().setSortIndicator(self.NUMBER, Qt.SortOrder.AscendingOrder)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        room = self.viewport().width() - sum(self.FIXED.values())
        narrow = room < 480
        self.setColumnHidden(self.FILE, narrow)
        title, artist = (room * 6 // 10, 0) if narrow else (room * 45 // 100, room * 22 // 100)
        widths = {**self.FIXED, self.TITLE: title, self.ARTIST: artist or room - title,
                  self.FILE: room - title - artist}
        for column, width in widths.items():
            self.setColumnWidth(column, width)


class Footer(QWidget):
    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addStretch(1)
        row.addWidget(label(f"Made by DejvoLD © {date.today().year}", "credits"))
        row.addSpacing(8)
        for name, url in LINKS:
            link = button("", lambda url=url: QDesktopServices.openUrl(QUrl(url)))
            link.setObjectName("link")
            link.setIcon(theme.icon(name.lower(), theme.MUTED))
            link.setIconSize(QSize(16, 16))
            link.setToolTip(name)
            link.setAccessibleName(name)
            row.addWidget(link)
        row.addSpacing(8)
        row.addWidget(label(f"{APP_NAME} {__version__}", "credits"))
        row.addStretch(1)


class Sheet(QDialog):
    """A short message with a title and one or two buttons."""

    def __init__(self, parent, title: str, text: str, confirm: str = "", close: str = "Close"):
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self.setFixedWidth(520)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 24, 24, 24)
        box.setSpacing(12)
        heading = label(title, "name", wrap=True)
        box.addWidget(heading)
        for paragraph in text.split("\n"):
            line = label(paragraph, "second", wrap=True)
            line.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.addWidget(line)
        box.addSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        row.addWidget(button(close, self.reject))
        if confirm:
            row.addWidget(button(confirm, self.accept, primary=True))
        box.addLayout(row)

    def showEvent(self, event):
        self.setFixedHeight(self.layout().totalHeightForWidth(self.width()))
        super().showEvent(event)
