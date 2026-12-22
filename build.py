"""Build the app for the system this runs on and test the result.

    pip install -r requirements.txt pyinstaller
    python build.py

Windows: dist/CrateRescue-<version>-windows-x64.zip     with "Crate Rescue.exe"
macOS:   dist/CrateRescue-<version>-macos-<arch>.zip    with "Crate Rescue.app"
Linux:   dist/CrateRescue-<version>-linux-<arch>.tar.gz with a folder to run from
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from crate_rescue import APP_NAME, __version__
from tests import fakeusb

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
SYSTEM = platform.system()
ARCH = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(platform.machine().lower(),
                                                                  platform.machine().lower())
PAPERS = ("LICENSE", "THIRD_PARTY.md")


def run(*command, **options) -> None:
    print("+", *command, flush=True)
    subprocess.run([str(part) for part in command], check=True, cwd=ROOT, **options)


def check(program: Path) -> None:
    """Let the finished app read a made-up drive with both kinds of library."""
    with tempfile.TemporaryDirectory() as folder:
        drive = fakeusb.build_drive(Path(folder) / "drive")
        fakeusb.build_onelibrary(drive)
        screen = {"QT_QPA_PLATFORM": "offscreen"} if SYSTEM == "Linux" else {}
        run(program, "--check", drive, timeout=120, env={**os.environ, **screen})


def main() -> int:
    for folder in (DIST, ROOT / "build"):
        shutil.rmtree(folder, ignore_errors=True)
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "crate-rescue.spec")

    name = f"{APP_NAME.replace(' ', '')}-{__version__}-"
    if SYSTEM == "Windows":
        program = DIST / f"{APP_NAME}.exe"
        check(program)
        result = DIST / f"{name}windows-{ARCH}.zip"
        with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in (program, *(ROOT / paper for paper in PAPERS)):
                archive.write(file, file.name)
    elif SYSTEM == "Darwin":
        app = DIST / f"{APP_NAME}.app"
        check(app / "Contents" / "MacOS" / APP_NAME)
        folder = DIST / APP_NAME.replace(" ", "")
        folder.mkdir()
        app.rename(folder / app.name)
        for paper in PAPERS:
            shutil.copy2(ROOT / paper, folder)
        result = DIST / f"{name}macos-{ARCH}.zip"
        run("ditto", "-c", "-k", "--sequesterRsrc", folder, result)     # keeps links and the signature
    else:
        folder = DIST / APP_NAME
        check(folder / APP_NAME)
        for paper in PAPERS:
            shutil.copy2(ROOT / paper, folder)
        result = DIST / f"{name}linux-{ARCH}.tar.gz"
        with tarfile.open(result, "w:gz") as archive:
            archive.add(folder, arcname=APP_NAME.replace(" ", ""))
    print(f"{result} ({result.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
