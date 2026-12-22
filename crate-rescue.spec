# PyInstaller recipe. Use it through build.py, which also tests and packs the result.
import re
import sys

sys.path.insert(0, SPECPATH)
from crate_rescue import APP_NAME, __version__

# Parts of Qt that come along but are never loaded by this app
UNUSED = re.compile(r"opengl32sw|qpdf|qdirect2d|virtualkeyboard|qt6?(quick|qml|pdf|network)|"
                    r"plugins/(tls|networkinformation)/|/translations/", re.IGNORECASE)


def needed(items):
    return [item for item in items if not UNUSED.search(item[0].replace("\\", "/"))]


parts = Analysis(["main.py"], datas=[("assets", "assets")], excludes=["tkinter"])
parts.binaries, parts.datas = needed(parts.binaries), needed(parts.datas)
code = PYZ(parts.pure)

if sys.platform == "win32":
    EXE(code, parts.scripts, parts.binaries, parts.datas, name=APP_NAME, icon="assets/icon.ico",
        console=False, upx=False)
else:
    program = EXE(code, parts.scripts, exclude_binaries=True, name=APP_NAME, console=False, upx=False)
    folder = COLLECT(program, parts.binaries, parts.datas, name=APP_NAME, upx=False)
    if sys.platform == "darwin":
        BUNDLE(folder, name=f"{APP_NAME}.app", icon="assets/icon.icns", version=__version__,
               bundle_identifier="io.github.davidbabjarcik.crate-rescue",
               info_plist={"NSRemovableVolumesUsageDescription":
                           "Crate Rescue reads the rekordbox library and the music on your USB drive."})
