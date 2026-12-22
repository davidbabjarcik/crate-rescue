"""Render assets/logo.svg to the icon files that Windows, macOS and Linux need."""
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ASSETS = Path(__file__).resolve().parent.parent / "assets"
MAC = {b"ic07": 128, b"ic08": 256, b"ic09": 512, b"ic11": 32, b"ic12": 64, b"ic13": 256, b"ic14": 512}


def png(logo: QSvgRenderer, size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    logo.render(painter, QRectF(0, 0, size, size))
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def main() -> int:
    app = QGuiApplication(sys.argv)
    logo = QSvgRenderer(str(ASSETS / "logo.svg"))
    (ASSETS / "icon.png").write_bytes(png(logo, 512))

    images = [(size, png(logo, size)) for size in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    head, offset = struct.pack("<3H", 0, 1, len(images)), 6 + 16 * len(images)
    for size, data in images:
        head += struct.pack("<4B2H2I", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    (ASSETS / "icon.ico").write_bytes(head + b"".join(data for _, data in images))

    parts = b"".join(kind + struct.pack(">I", 8 + len(data)) + data
                     for kind, data in ((kind, png(logo, size)) for kind, size in MAC.items()))
    (ASSETS / "icon.icns").write_bytes(b"icns" + struct.pack(">I", 8 + len(parts)) + parts)
    app.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
