"""Black panels, white type and one red that always means damage."""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path
from string import Template

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "assets"

BG, PANEL, HOVER, RAISED, SELECT = "#0a0a0a", "#121212", "#1a1a1a", "#202020", "#333333"
LINE, LINE_STRONG = "rgba(255,255,255,0.10)", "rgba(255,255,255,0.22)"
TEXT, SECOND, MUTED, WHITE, DAMAGE = "#f2f2f2", "#b8b8b8", "#8c8c8c", "#ffffff", "#ff4d4f"

STYLE = Template("""
* { color: $TEXT; font-size: 13px; font-family: "Segoe UI Variable Text", "Segoe UI",
    ".AppleSystemUIFont", "Helvetica Neue", "Ubuntu", "Noto Sans", sans-serif; }
QMainWindow, QDialog { background: $BG; }
QLabel, QCheckBox { background: transparent; }
QLabel#title { font-size: 24px; font-weight: 500; font-family: "Segoe UI Variable Display", "Segoe UI",
    ".AppleSystemUIFont", "Helvetica Neue", "Ubuntu", "Noto Sans", sans-serif; }
QLabel#name { font-size: 15px; font-weight: 600; }
QLabel#second { color: $SECOND; }
QLabel#muted, QLabel#credits { color: $MUTED; }
QLabel#credits { font-size: 12px; }

QPushButton { background: $RAISED; border: 1px solid $LINE; border-radius: 8px; padding: 0 16px;
    min-height: 34px; }
QPushButton:hover { background: #2a2a2a; border-color: $LINE_STRONG; }
QPushButton:pressed { background: $HOVER; }
QPushButton:focus { border-color: $WHITE; }
QPushButton:disabled { color: #6e6e6e; background: $PANEL; }
QPushButton#primary { background: $WHITE; border-color: $WHITE; color: $BG; font-weight: 600; }
QPushButton#primary:hover { background: #d9d9d9; border-color: #d9d9d9; }
QPushButton#primary:pressed { background: #bfbfbf; border-color: #bfbfbf; }
QPushButton#primary:focus { border: 2px solid $MUTED; }
QPushButton#primary:disabled { background: $RAISED; border-color: $LINE; color: #6e6e6e; }
QPushButton#link { background: transparent; border: 1px solid transparent; border-radius: 6px;
    padding: 0; min-width: 28px; min-height: 26px; }
QPushButton#link:hover { background: $RAISED; }
QPushButton#link:focus { border-color: $WHITE; }

QLineEdit { background: $PANEL; border: 1px solid $LINE; border-radius: 8px; padding: 0 8px;
    min-height: 34px; selection-background-color: $WHITE; selection-color: $BG; }
QLineEdit:focus { border-color: $WHITE; }

QTreeView, QTableView, QListWidget { background: $PANEL; border: 1px solid $LINE; border-radius: 10px;
    outline: 0; show-decoration-selected: 1; }
QTreeView:focus, QTableView:focus, QListWidget:focus { border-color: $MUTED; }
QTreeView::item, QTableView::item { padding: 0 8px; border: 0; }
QTreeView::item { min-height: 30px; padding: 0 8px 0 4px; }
QTreeView::item:hover, QTableView::item:hover { background: $HOVER; }
QTreeView::branch:hover { background: $HOVER; }
QTreeView::item:selected, QTreeView::branch:selected, QTableView::item:selected { background: $SELECT; }
QListWidget { padding: 4px; }
QListWidget::item { min-height: 48px; padding: 0 12px; border-radius: 6px; }
QListWidget::item:hover { background: $HOVER; }
QListWidget::item:selected { background: $SELECT; }
QTreeView::branch:has-children:closed { image: url($ICONS/chevron-right.svg); }
QTreeView::branch:has-children:open { image: url($ICONS/chevron-down.svg); }
QTreeView::indicator, QCheckBox::indicator { width: 16px; height: 16px; }
QTreeView::indicator:unchecked, QCheckBox::indicator:unchecked { image: url($ICONS/box.svg); }
QTreeView::indicator:checked, QCheckBox::indicator:checked { image: url($ICONS/box-checked.svg); }
QTreeView::indicator:indeterminate { image: url($ICONS/box-partial.svg); }
QCheckBox { spacing: 8px; color: $SECOND; border: 1px solid transparent; border-radius: 4px;
    padding: 2px 4px; }
QCheckBox:hover { color: $TEXT; }
QCheckBox:focus { border-color: $MUTED; }

QHeaderView, QTableCornerButton::section { background: $PANEL; }
QHeaderView::section { background: $PANEL; color: $MUTED; border: 0; border-bottom: 1px solid $LINE;
    padding: 0 11px; min-height: 32px; font-weight: 400; }
QHeaderView::section:hover { color: $TEXT; }
QHeaderView::down-arrow, QHeaderView::up-arrow { width: 10px; height: 10px;
    subcontrol-origin: margin; subcontrol-position: top center; }
QHeaderView::up-arrow { image: url($ICONS/sort-up.svg); }
QHeaderView::down-arrow { image: url($ICONS/sort-down.svg); }

QProgressBar { background: $RAISED; border: 0; border-radius: 2px; min-height: 4px; max-height: 4px; }
QProgressBar::chunk { background: $WHITE; border-radius: 2px; }
QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: #4a4a4a; border-radius: 4px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background: #6e6e6e; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: transparent; }
QToolTip { background: $RAISED; color: $TEXT; border: 1px solid #4a4a4a; padding: 4px 8px; }
""")


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    if hasattr(app.styleHints(), "setColorScheme"):     # dark title bars, Qt 6.8 and newer
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    palette, role = QPalette(), QPalette.ColorRole
    for name, color in ((role.Window, BG), (role.Base, PANEL), (role.AlternateBase, PANEL),
                        (role.Button, RAISED), (role.Text, TEXT), (role.WindowText, TEXT),
                        (role.ButtonText, TEXT), (role.ToolTipBase, RAISED), (role.ToolTipText, TEXT),
                        (role.PlaceholderText, MUTED), (role.Highlight, SELECT),
                        (role.HighlightedText, WHITE)):
        palette.setColor(name, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(STYLE.substitute(globals(), ICONS=(ASSETS / "icons").as_posix()))
    app.setWindowIcon(QIcon(str(ASSETS / "icon.png")))


@lru_cache(maxsize=None)
def pixmap(name: str, color: str = SECOND, size: int = 16, scale: float = 2) -> QPixmap:
    file = ASSETS / f"{name}.svg" if name == "logo" else ASSETS / "icons" / f"{name}.svg"
    svg = file.read_text(encoding="utf-8").replace("currentColor", color)
    image = QPixmap(round(size * scale), round(size * scale))
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(image.rect()))
    painter.end()
    image.setDevicePixelRatio(scale)
    return image


@lru_cache(maxsize=None)
def icon(name: str, color: str = SECOND, size: int = 16) -> QIcon:
    """The same picture in every state, so a selected row does not dim it."""
    result = QIcon()
    for scale in (1, 1.25, 1.5, 2, 3):
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
            result.addPixmap(pixmap(name, color, size, scale), mode)
    return result
