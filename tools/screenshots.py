"""Render the pictures for the README. The drive and all names on it are made up.

    python tools/screenshots.py
"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_SCALE_FACTOR", "1.25")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from crate_rescue import library, theme, ui  # noqa: E402
from tools import demo_drive  # noqa: E402

OUT = ROOT / "docs" / "screenshots"
SCALE = 14_000                      # the made-up audio files hold only a few hundred bytes


def main() -> int:
    app = QApplication(sys.argv)
    theme.apply(app)
    load = library.load

    def load_scaled(root, progress):
        lib = load(root, progress)
        for track in [*lib.tracks.values(), *lib.unlisted]:
            track.size *= SCALE
            track.listed_size *= SCALE
        return lib

    def settle(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end or window.busy and not hold:
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)

    def save(widget, name):
        OUT.mkdir(parents=True, exist_ok=True)
        widget.grab().save(str(OUT / f"{name}.png"))

    def find(name):
        return window.tree.findItems(name, Qt.MatchFlag.MatchRecursive)[0]

    library.load, ui.mounted, hold = load_scaled, lambda: [], []
    window = ui.MainWindow()
    window.show()
    settle(0.5)
    window.show_drives([(Path("E:/"), "SUNSET", 64e9, 2.1e9), (Path("F:/"), "BACKUP", 32e9, 11.8e9)])
    settle(0.2)
    save(window, "start")

    with tempfile.TemporaryDirectory() as folder:
        window.open(demo_drive.build(Path(folder) / "SUNSET"))
        settle(1)
        window.place.setText("E:\\")
        find("Weddings").setCheckState(0, Qt.CheckState.Unchecked)
        window.tree.setCurrentItem(find("Peak time"))
        settle(0.2)
        save(window, "library")

        def job(worker):
            total = 17.6e9
            worker.step.emit(0, total, "")
            time.sleep(4.2)
            worker.step.emit(7.4e9, total, "014 - Odd Reyes - Copper Window (Dub).mp3")
            while hold:
                time.sleep(0.05)

        hold.append(True)
        window.run(job, lambda _: None, "", stoppable=True)
        settle(5)
        window.busy_text.setText(window.busy_text.text().replace("less than a minute", "about 9 min"))
        save(window, "copying")
        hold.clear()
        settle(0.2)

        def take_dialog():
            dialog = app.activeModalWidget()
            save(dialog, "repair")
            dialog.reject()

        QTimer.singleShot(400, take_dialog)
        window.repair()
    window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
