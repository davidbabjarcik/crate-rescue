"""Everything that can still be learned from a rekordbox USB drive.

Three sources are combined: export.pdb (read by most players), exportLibrary.db (OneLibrary,
read by newer ones) and the audio files that are actually on the drive.
"""
from __future__ import annotations

import os
import shutil
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from . import onelibrary
from . import pdb as P

AUDIO = {".mp3", ".m4a", ".aac", ".wav", ".aif", ".aiff", ".flac", ".alac", ".mp4", ".ogg"}
EXTRA_FOLDER = "Only in exportLibrary.db"


@dataclass
class Track:
    id: int
    path: str                     # "/Contents/..." below the root of the drive
    title: str = ""
    artist: str = ""
    album: str = ""
    genre: str = ""
    key: str = ""
    comment: str = ""
    bpm: float = 0.0
    duration: int = 0
    bitrate: int = 0
    sample_rate: int = 0
    year: int = 0
    rating: int = 0               # 0 to 5
    analysis: str = ""            # path of the ANLZ0000.DAT file
    listed_size: int = 0          # file size according to the library
    file: Path | None = None      # the audio file, None when it is gone
    size: int = 0                 # its size on the drive
    recovered: bool = False       # export.pdb does not list this track any more
    row: P.Row | None = None      # its row in export.pdb

    @property
    def short(self) -> bool:
        return self.file is not None and self.size < self.listed_size * 0.9


@dataclass
class Node:
    id: int
    name: str
    parent: int = 0
    folder: bool = False
    order: int = 0
    tracks: list = field(default_factory=list)   # track ids in playlist order
    gone: list = field(default_factory=list)     # (position, name) of tracks that no longer exist


@dataclass
class Finding:
    text: str
    serious: bool = True


@dataclass
class Library:
    root: Path
    tracks: dict = field(default_factory=dict)      # id -> Track
    nodes: dict = field(default_factory=dict)       # id -> Node
    unlisted: list = field(default_factory=list)    # Tracks for audio files that no library lists
    findings: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    data: bytes = b""                               # export.pdb as it is on the drive
    db: P.Pdb = field(default_factory=P.Pdb)
    entries: list = field(default_factory=list)     # (playlist entry in export.pdb, track id or None)

    def children(self, parent: int) -> list:
        return sorted((n for n in self.nodes.values() if n.parent == parent),
                      key=lambda n: (n.order, n.id))

    def folder_path(self, node: Node) -> list:
        names = []
        while node:
            names.append(node.name)
            node = self.nodes.get(node.parent)
        return names[::-1]

    @property
    def playlists(self) -> list:
        return [n for n in self.nodes.values() if not n.folder]

    @property
    def loose(self) -> list:
        """Tracks that are in no playlist."""
        used = {t for n in self.nodes.values() for t in n.tracks}
        return [t for t in self.tracks.values() if t.id not in used]

    def report(self, text: str, serious: bool = True) -> None:
        self.findings.append(Finding(text, serious))


def count(number: int, noun: str) -> str:
    """count(2, "entry") -> "2 entries" """
    if number != 1:
        noun = noun[:-1] + "ies" if noun.endswith("y") else noun + "s"
    return f"{number:,} {noun}"


def megabytes(size: float) -> str:
    return f"{size / 1e9:,.1f} GB" if size >= 1e9 else f"{size / 1e6:,.1f} MB"


def path_key(path: str) -> str:
    return unicodedata.normalize("NFC", path.replace("\\", "/")).casefold()


def rekordbox_dir(root: Path) -> Path | None:
    for base in ("PIONEER", ".PIONEER"):
        path = Path(root) / base / "rekordbox"
        if path.is_dir():
            return path
    return None


def looks_like_drive(root: Path) -> bool:
    root = Path(root)
    return rekordbox_dir(root) is not None or (root / "Contents").is_dir()


def load(root: Path, progress=lambda text: None) -> Library:
    lib = Library(Path(root))
    if not lib.root.is_dir():
        raise OSError(f"{lib.root} is no longer connected")
    progress("Listing the audio files")
    files = _list_audio(lib)
    folder, one = rekordbox_dir(lib.root), None
    if folder is None:
        lib.report("There is no PIONEER/rekordbox folder on this drive")
    else:
        progress("Reading export.pdb")
        _read_pdb(lib, folder)
        progress("Reading exportLibrary.db")
        one = _read_onelibrary(lib, folder / "exportLibrary.db")

    by_path, numbers = _collect_tracks(lib, files, one)
    _collect_playlists(lib, one, by_path, numbers)
    _fix_tree(lib)

    for key, (path, file, size) in sorted(files.items()):
        if key not in by_path:
            lib.unlisted.append(Track(0, path, title=file.stem, file=file, size=size))
    if not lib.tracks and lib.unlisted:
        progress("Reading the tags of the audio files")
        _from_files(lib)
    _check_files(lib)
    return lib


# --- reading ------------------------------------------------------------------------------

def _list_audio(lib: Library) -> dict:
    """All audio files in the Contents folder: path key -> (path, file, size)."""
    files, unreadable = {}, 0
    folders = [("/Contents", lib.root / "Contents")]
    while folders:
        name, folder = folders.pop()
        try:
            entries = list(os.scandir(folder))
        except FileNotFoundError:
            continue
        except OSError:
            unreadable += 1
            continue
        for entry in entries:
            path = f"{name}/{entry.name}"
            try:
                if entry.is_dir(follow_symlinks=False):
                    folders.append((path, Path(entry.path)))
                elif Path(entry.name).suffix.lower() in AUDIO and not entry.name.startswith("._"):
                    files[path_key(path)] = (path, Path(entry.path), entry.stat().st_size)
            except OSError:
                unreadable += 1
    if unreadable:
        lib.report(f"{count(unreadable, 'folder')} on the drive cannot be read, "
                   "so the file system is damaged too")
    return files


def _read_pdb(lib: Library, folder: Path) -> None:
    try:
        lib.data = (folder / "export.pdb").read_bytes()
    except FileNotFoundError:
        lib.report("export.pdb, the library that most players read, is missing")
    except OSError as error:
        lib.report(f"export.pdb cannot be read from the drive ({error.strerror})")
    lib.db = P.parse(lib.data)
    if lib.db.rows.get(P.TRACKS):
        lib.sources.append("export.pdb")
    if (folder / "brokendb").exists():
        lib.report("rekordbox has marked this library as damaged")
    try:
        extra = (folder / "exportExt.pdb").read_bytes()
    except OSError:
        return
    if not P.parse(extra, {}).structure_ok:
        lib.report("exportExt.pdb, which holds the My Tag data, is damaged")


def _read_onelibrary(lib: Library, path: Path):
    if not path.is_file():
        return None
    try:
        one = onelibrary.read(path)
    except Exception:  # a damaged SQLite file can fail in many ways
        lib.report("exportLibrary.db, the library for newer players, cannot be read")
        return None
    if one.tracks:
        lib.sources.append("exportLibrary.db")
    return one


# --- combining ----------------------------------------------------------------------------

def _outside(root: Path, path: str) -> tuple:
    """A track that is not in Contents. Paths that leave the drive are refused."""
    parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or ".." in parts or any(":" in p or "\x00" in p for p in parts):
        return None, 0
    file = root.joinpath(*parts)
    try:
        return (file, file.stat().st_size) if file.is_file() else (None, 0)
    except OSError:
        return None, 0


def _collect_tracks(lib: Library, files: dict, one) -> tuple[dict, dict]:
    """One track per audio path.

    Returns {path key: track id} and {number in export.pdb: [track ids]}. A damaged library can
    use one number for several tracks; the linked row comes first then.
    """
    db = lib.db
    names = {table: {r.data["id"]: r.data["name"] for r in reversed(db.rows.get(table, []))}
             for table in (P.ARTISTS, P.ALBUMS, P.GENRES, P.KEYS)}
    rows = db.rows.get(P.TRACKS, [])
    spare = max([r.data["id"] for r in rows] + list(one.tracks if one else ()) + [0])
    whole = P.TRACKS in db.chains and P.TRACKS not in db.broken
    by_path, numbers = {}, {}

    def add(number: int, path: str, row=None, needs_file=False, **values):
        nonlocal spare
        key = path_key(path)
        if key in by_path:
            return by_path[key]
        file, size = files[key][1:] if key in files else _outside(lib.root, path)
        if needs_file and file is None:
            return None
        if number in lib.tracks:
            number = spare = spare + 1
        lib.tracks[number] = Track(number, path, row=row, file=file, size=size, **values)
        by_path[key] = number
        return number

    for row in db.select(P.TRACKS, P.LIVE, P.LOST):
        r, lost = row.data, row.state == P.LOST
        ident = add(r["id"], r["path"], row, needs_file=lost and whole, recovered=lost,
                    title=r["title"], comment=r["comment"], bpm=r["tempo"] / 100,
                    artist=names[P.ARTISTS].get(r["artist_id"], ""),
                    album=names[P.ALBUMS].get(r["album_id"], ""),
                    genre=names[P.GENRES].get(r["genre_id"], ""),
                    key=names[P.KEYS].get(r["key_id"], ""),
                    duration=r["duration"], bitrate=r["bitrate"], sample_rate=r["sample_rate"],
                    year=r["year"], rating=min(r["rating"], 5), listed_size=r["size"],
                    analysis=r["analysis"])
        if ident and ident not in numbers.setdefault(r["id"], []):
            numbers[r["id"]].append(ident)
    for r in one.tracks.values() if one else ():
        add(r["id"], r["path"], needs_file=whole and bool(rows), recovered=True, title=r["title"],
            comment=r["comment"], bpm=r["tempo"] / 100, artist=r["artist"], album=r["album"],
            genre=r["genre"], key=r["key"], duration=r["duration"], bitrate=r["bitrate"],
            sample_rate=r["sample_rate"], year=r["year"], rating=min(r["rating"], 5),
            listed_size=r["size"], analysis=r["analysis"])
    return by_path, numbers


def _overlap(a: set, b: set) -> float:
    return len(a & b) / min(len(a), len(b)) if a and b else float(a == b)


def _collect_playlists(lib: Library, one, by_path: dict, numbers: dict) -> None:
    db = lib.db
    for row in db.select(P.PLAYLISTS, P.LIVE, P.LOST):
        r = row.data
        if r["id"] not in lib.nodes:
            lib.nodes[r["id"]] = Node(r["id"], r["name"], r["parent"], r["folder"], r["order"])

    # Entries on disconnected pages only fill positions that are empty.
    slots = {}
    for row in db.select(P.ENTRIES, P.LIVE, P.LOST):
        r = row.data
        same = slots.setdefault(r["playlist"], {}).setdefault(r["index"], [])
        if not same or row.state == P.LIVE and all(r["track"] != s.data["track"] for s in same):
            same.append(row)
    lists = {number: [row for index in sorted(found) for row in found[index]]
             for number, found in slots.items()}
    for number in lists:
        if number not in lib.nodes or lib.nodes[number].folder:
            lib.nodes[number] = Node(number, "", order=1_000_000)

    # Find the same playlists in exportLibrary.db. Their numbers can differ.
    others = {i: x for i, x in one.playlists.items() if not x.folder} if one else {}
    ours = {n.id: {numbers[r.data["track"]][0] for r in lists.get(n.id, ())
                   if numbers.get(r.data["track"])} for n in lib.playlists}
    theirs = {i: [by_path.get(path_key(p)) if p else None for p in x.paths]
              for i, x in others.items()}
    twins = {i: i for i, x in others.items() if i in ours and lib.nodes[i].name == x.name}
    free = set(ours) - set(twins)
    for i, x in others.items():
        if i not in twins:
            fits = [(_overlap(ours[n], set(theirs[i]) - {None}), n == i, n) for n in free
                    if lib.nodes[n].name in (x.name, "")]
            if fits and max(fits)[0] >= 0.5:
                twins[i] = max(fits)[2]
                free.discard(twins[i])
    mates = {n: theirs[i] for i, n in twins.items()}

    # Which track does each entry mean? When its number is lost or used twice, the same
    # position in exportLibrary.db decides, then the row that rekordbox deleted.
    erased = {r.data["id"]: r.data for r in reversed(db.select(P.TRACKS, P.DELETED))}
    for number, rows in lists.items():
        node, mate = lib.nodes[number], mates.get(number, [])
        for position, row in enumerate(rows):
            options = numbers.get(row.data["track"], [])
            hint = mate[position] if len(mate) == len(rows) else None
            old = erased.get(row.data["track"])
            if len(options) > 1 and hint in options:
                ident = hint
            elif options:
                ident = options[0]
            else:
                ident = hint or (by_path.get(path_key(old["path"])) if old else None)
            lib.entries.append((row, ident))
            if ident:
                node.tracks.append(ident)
            else:
                name = old and (old["title"] or old["path"].rsplit("/", 1)[-1])
                node.gone.append((position + 1, name or "unknown track"))

    # Add what only exportLibrary.db knows.
    sound = (all(t in db.chains and t not in db.broken and not db.lost_pages.get(t)
                 for t in (P.PLAYLISTS, P.ENTRIES)) and not db.bad_rows)
    spare = max(list(lib.nodes) + list(one.playlists if one else ()) + [0])

    def new(name, parent, folder=False, order=0, tracks=()) -> int:
        nonlocal spare
        spare += 1
        lib.nodes[spare] = Node(spare, name, parent, folder, order, list(tracks))
        return spare

    def place(number: int, depth: int = 0) -> int:
        """The folder of a playlist in exportLibrary.db, created here when it is missing."""
        folder = one.playlists.get(number)
        if folder is None or depth > 20:
            return 0
        parent = place(folder.parent, depth + 1)
        for node in lib.nodes.values():
            if node.folder and node.parent == parent and node.name == folder.name:
                return node.id
        return new(folder.name, parent, True, folder.order)

    extra = 0
    for i, x in others.items():
        tracks = [t for t in theirs[i] if t]
        if i in twins:
            node = lib.nodes[twins[i]]
            if not node.name:
                node.name, node.parent, node.order = x.name, place(x.parent), x.order
            if not sound and len(tracks) > len(node.tracks):
                node.tracks, node.gone = tracks, []
        elif not sound:
            new(x.name, place(x.parent), order=x.order, tracks=tracks)
        elif tracks:
            extra = extra or new(EXTRA_FOLDER, 0, True, 1_000_001)
            new(x.name, extra, order=x.order, tracks=tracks)


def _fix_tree(lib: Library) -> None:
    """Every node gets a name and hangs under an existing folder, without loops."""
    for node in lib.nodes.values():
        node.name = node.name or f"Playlist {node.id} (name lost)"
        parent = lib.nodes.get(node.parent)
        if parent is None or not parent.folder:
            node.parent = 0
    for node in lib.nodes.values():
        seen, current = set(), node
        while current.parent:
            if current.id in seen:
                current.parent = 0
                break
            seen.add(current.id)
            current = lib.nodes[current.parent]


def _from_files(lib: Library) -> None:
    """No library survived: build the tracks from the audio files and their tags."""
    from tinytag import TinyTag
    for number, track in enumerate(lib.unlisted, 1):
        track.id = number
        try:
            tags = TinyTag.get(track.file)
        except Exception:  # damaged file: keep it without tags
            tags = TinyTag()
        track.title = tags.title or track.title
        track.artist, track.album, track.genre = tags.artist or "", tags.album or "", tags.genre or ""
        track.duration, track.bitrate = int(tags.duration or 0), int(tags.bitrate or 0)
        track.sample_rate = int(tags.samplerate or 0)
        lib.tracks[number] = track
    lib.unlisted = []
    lib.sources.append("the audio files")
    lib.report("No library can be read, so the playlists are lost. "
               "The tracks come from the audio files")


def _check_files(lib: Library) -> None:
    gone = sum(t.file is None for t in lib.tracks.values())
    if gone:
        lib.report(f"{count(gone, 'track')} without an audio file on the drive", serious=False)
    short = sum(t.short for t in lib.tracks.values())
    if short:
        lib.report(f"{count(short, 'audio file')} possibly cut short", serious=False)
    if lib.unlisted:
        lib.report(f"{count(len(lib.unlisted), 'audio file')} that no library lists", serious=False)
    try:
        free = shutil.disk_usage(lib.root).free
    except OSError:
        return
    if free < len(lib.data):
        lib.report(f"Only {megabytes(free)} free, the library takes {megabytes(len(lib.data))}",
                   serious=False)
