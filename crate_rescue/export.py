"""Copy playlists to folders on the computer and write a rekordbox XML."""
from __future__ import annotations

import errno
import os
import re
import shutil
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from . import APP_NAME, __version__, anlz
from .library import Library, Track, megabytes

RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10))}
CHUNK = 1024 * 1024
KINDS = {".aif": "AIFF File", ".mp4": "M4A File", ".alac": "M4A File"}      # the others keep their name
CUT = 48                            # rekordbox cuts file names on the drive at this length
LOOSE = "_In no playlist"
UNLISTED = "_Not in the library"
REPORT = "Crate Rescue report.txt"
XML = "Crate Rescue playlists.xml"


@dataclass
class Group:
    folders: list                   # safe folder names below the destination
    tracks: list
    node: int = 0                   # playlist id, 0 for the two extra folders


@dataclass
class Result:
    copied: int = 0
    linked: int = 0                 # repeated tracks that share the space of the first copy
    skipped: int = 0                # already there from an earlier run
    failed: list = field(default_factory=list)      # (path on the drive, reason)
    locations: dict = field(default_factory=dict)   # track id -> copied file
    cancelled: bool = False


class _Stopped(Exception):
    """The user stopped the copy in the middle of a file."""


# --- names --------------------------------------------------------------------------------

def safe_name(name: str, limit: int = 120) -> str:
    """A name that Windows, macOS and Linux accept. Keeps the file extension."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().rstrip(". ")
    stem, ext = os.path.splitext(name)
    if len(ext) > 6:
        stem, ext = name, ""
    while stem and (len(stem) + len(ext) > limit or len((stem + ext).encode()) > 240):
        stem = stem[:-1]
    name = stem.rstrip(". ") + ext if ext else stem.rstrip(". ")
    if name.split(".")[0].upper() in RESERVED:
        name = "_" + name
    return name or "_"


def _unique(name: str, taken: set) -> str:
    """The name, or "name (2)" when its folder already holds one like it."""
    result, number = name, 1
    while result.casefold() in taken:
        number += 1
        result = f"{name} ({number})"
    taken.add(result.casefold())
    return result


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def full_name(track: Track) -> str:
    """The file name, completed from title and artist when rekordbox has cut it off."""
    name = track.path.rsplit("/", 1)[-1]
    stem, ext = os.path.splitext(name)
    if len(name) < CUT:
        return name
    stem = re.sub(r"-\d+$", "", stem)       # added when two files got the same short name
    for start in [0] + [m.start() for m in re.finditer(r"(?<=\s)[^\W_]", stem)]:
        begin = _plain(stem[start:])        # skip a prefix like "[site] - " if necessary
        if len(begin) < 10:
            break
        for text in (track.title, f"{track.artist} - {track.title}", f"{track.title} - {track.artist}"):
            if _plain(text).startswith(begin):
                return stem[:start] + text.strip() + ext
    return name


# --- copying ------------------------------------------------------------------------------

def plan(lib: Library, chosen=None, loose: bool = True, unlisted: bool = True) -> list:
    """Groups to copy. `chosen` limits them to playlists with these ids."""
    groups, top = [], set()

    def walk(parent, prefix, taken):
        for node in lib.children(parent):
            folders = prefix + [_unique(safe_name(node.name, 60), taken)]
            if node.folder:
                walk(node.id, folders, set())
            elif chosen is None or node.id in chosen:
                groups.append(Group(folders, [lib.tracks[t] for t in node.tracks], node.id))

    walk(0, [], top)
    if loose and lib.loose:
        groups.append(Group([_unique(LOOSE, top)], lib.loose))
    if unlisted and lib.unlisted:
        groups.append(Group([_unique(UNLISTED, top)], lib.unlisted))
    return groups


def _prepare(groups: list, destination: Path, numbering: bool) -> list:
    """Choose all file names. Returns [(folder, [(track, target, already there)])]."""
    work = []
    for group in groups:
        folder = destination.joinpath(*group.folders)
        # Explorer and rekordbox cannot open paths longer than 260 characters on Windows.
        room = 245 - len(str(folder)) if sys.platform == "win32" else 120
        taken, jobs = set(), []
        for position, track in enumerate(group.tracks, 1):
            prefix = f"{position:03d} - " if numbering and group.node else ""
            name = safe_name(prefix + full_name(track), max(24, min(120, room)))
            stem, ext = os.path.splitext(name)
            for n in range(1, 10_000):
                target = folder / (name if n == 1 else f"{stem} ({n}){ext}")
                if target.name.casefold() in taken:
                    continue
                there = target.exists()
                if there and target.stat().st_size != track.size:
                    continue                # someone else's file: never overwrite it
                break
            taken.add(target.name.casefold())
            jobs.append((track, target, there))
        work.append((folder, jobs))
    return work


def _can_link(folder: Path) -> bool:
    """Whether one file can appear in several folders without using space twice."""
    one, two = folder / ".crate-rescue-1", folder / ".crate-rescue-2"
    try:
        one.write_bytes(b"")
        os.link(one, two)
        return True
    except OSError:
        return False
    finally:
        one.unlink(missing_ok=True)
        two.unlink(missing_ok=True)


def _space(work: list, links: bool) -> int:
    ready, total = set(), 0
    for _, jobs in work:
        for track, _, there in jobs:
            if track.file and not there and not (links and track.file in ready):
                total += track.size
            if track.file:
                ready.add(track.file)
    return total


def _copy_file(source: Path, target: Path, size: int, advance) -> None:
    part = target.with_name(target.name + ".part")
    try:
        with open(source, "rb") as src, open(part, "wb") as dst:
            while chunk := src.read(CHUNK):
                dst.write(chunk)
                advance(len(chunk))
        if part.stat().st_size != size:
            raise OSError("the copy has a different size than the original")
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)


def copy(lib: Library, groups: list, destination: Path, numbering: bool = True, share: bool = True,
         progress=lambda done, total, name: None, cancelled=lambda: False) -> Result:
    """Copy the groups. Existing files are kept, so a stopped copy can be continued."""
    destination = Path(destination)
    new = not destination.exists()
    destination.mkdir(parents=True, exist_ok=True)
    work = _prepare(groups, destination, numbering)
    links = share and _can_link(destination)
    total, free = _space(work, links), shutil.disk_usage(destination).free
    if total > free:
        if new:                         # do not leave an empty folder behind
            with suppress(OSError):
                destination.rmdir()
        raise OSError(f"This selection needs {megabytes(total)}, but only {megabytes(free)} are free "
                      f"in {destination}. Tick fewer playlists or choose another disk.")
    result, ready, done = Result(), {}, 0

    for folder, jobs in work:
        names = []
        for track, target, there in jobs:
            if cancelled():
                result.cancelled = True
                return result
            source = track.file
            if source is None:
                result.failed.append((track.path, "the audio file is not on the drive"))
                continue
            before = done

            def advance(size):
                nonlocal done
                done += size
                progress(done, total, target.name)
                if cancelled():
                    raise _Stopped

            try:
                folder.mkdir(parents=True, exist_ok=True)
                if there:
                    result.skipped += 1
                elif links and source in ready:
                    os.link(ready[source], target)
                    result.linked += 1
                else:
                    progress(done, total, target.name)
                    _copy_file(source, target, track.size, advance)
                    result.copied += 1
            except _Stopped:
                result.cancelled = True
                return result
            except OSError as error:
                if error.errno == errno.ENOSPC:
                    raise OSError(f"The disk with {destination} is full") from error
                if not lib.root.exists():
                    raise OSError("The USB drive was disconnected. Plug it in and copy again, "
                                  "finished files are kept.") from error
                result.failed.append((track.path, error.strerror or str(error)))
                done = before + track.size
                continue
            ready.setdefault(source, target)
            names.append(target.name)
            if track.id:
                result.locations.setdefault(track.id, target)
        if names:
            (folder / f"{folder.name}.m3u8").write_text(
                "#EXTM3U\n" + "\n".join(names) + "\n", encoding="utf-8")
    return result


def write_report(lib: Library, groups: list, result: Result, destination: Path) -> Path | None:
    """List everything that is missing from the copy. Returns None when nothing is."""
    lines = []
    if result.failed:
        lines += ["Files that could not be copied", ""]
        lines += [f"{path}\t{reason}" for path, reason in result.failed] + [""]
    gone = [(lib.nodes[g.node], *item) for g in groups if g.node for item in lib.nodes[g.node].gone]
    if gone:
        lines += ["Playlist entries whose track is no longer on the drive", ""]
        lines += [f"{' / '.join(lib.folder_path(node))}\tposition {position}\t{name}"
                  for node, position, name in gone] + [""]
    if not lines:
        return None
    file = Path(destination) / REPORT
    file.write_text("\n".join(lines), encoding="utf-8")
    return file


# --- rekordbox XML ------------------------------------------------------------------------

def _clean(text: str) -> str:
    """Drop characters that XML cannot contain (damaged rows may hold them)."""
    return re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text)


def _analysis(lib: Library, track: Track) -> anlz.Analysis:
    parts = track.analysis.strip("/").split("/")
    if len(parts) < 2 or ".." in parts or ":" in track.analysis:
        return anlz.Analysis()
    return anlz.read(lib.root.joinpath(*parts))


def write_xml(lib: Library, path: Path, files: dict | None = None, chosen=None,
              progress=lambda done, total, name: None, cancelled=lambda: False) -> int:
    """Write playlists, tracks, cue points and beat grids. Returns the number of tracks.

    `files` maps track ids to their location. Without it the XML points at the USB drive.
    """
    if files is None:
        files = {t.id: t.file for t in lib.tracks.values() if t.file}
    root = ET.Element("DJ_PLAYLISTS", Version="1.0.0")
    ET.SubElement(root, "PRODUCT", Name=APP_NAME, Version=__version__, Company="")
    collection = ET.SubElement(root, "COLLECTION", Entries=str(len(files)))
    for number, (ident, file) in enumerate(files.items(), 1):
        if cancelled():
            return 0
        track = lib.tracks[ident]
        progress(number, len(files), track.title)
        url = "file://localhost/" + urllib.parse.quote(file.absolute().as_posix().lstrip("/"), safe="/:")
        node = ET.SubElement(collection, "TRACK", dict(
            TrackID=str(track.id), Name=_clean(track.title or file.stem), Artist=_clean(track.artist),
            Album=_clean(track.album), Genre=_clean(track.genre), Comments=_clean(track.comment),
            Kind=KINDS.get(file.suffix.lower(), f"{file.suffix[1:].upper()} File"),
            Tonality=_clean(track.key), Size=str(track.size), TotalTime=str(track.duration),
            AverageBpm=f"{track.bpm:.2f}", Year=str(track.year), BitRate=str(track.bitrate),
            SampleRate=str(track.sample_rate), Rating=str(track.rating * 51), Location=url))
        analysis = _analysis(lib, track)
        for start, bpm, beat in analysis.grid:
            ET.SubElement(node, "TEMPO", Inizio=f"{start:.3f}", Bpm=f"{bpm:.2f}", Metro="4/4",
                          Battito=str(beat))
        for cue in analysis.cues:
            mark = dict(Name=_clean(cue.name), Type="0" if cue.end is None else "4",
                        Start=f"{cue.start / 1000:.3f}", Num=str(cue.hot - 1))
            if cue.end is not None:
                mark["End"] = f"{cue.end / 1000:.3f}"
            if cue.color and cue.hot:
                mark.update(zip(("Red", "Green", "Blue"), map(str, cue.color)))
            ET.SubElement(node, "POSITION_MARK", mark)

    def walk(element, parent):
        added, taken = 0, set()             # rekordbox wants every name once in a folder
        for node in lib.children(parent):
            name = _unique(_clean(node.name), taken)
            if node.folder:
                folder = ET.Element("NODE", Type="0", Name=name)
                if walk(folder, node.id) or chosen is None:
                    element.append(folder)
                    added += 1
            elif chosen is None or node.id in chosen:
                ids = [t for t in node.tracks if t in files]
                item = ET.SubElement(element, "NODE", Type="1", Name=name, KeyType="0",
                                     Entries=str(len(ids)))
                for ident in ids:
                    ET.SubElement(item, "TRACK", Key=str(ident))
                added += 1
        element.set("Count", str(added))
        return added

    walk(ET.SubElement(ET.SubElement(root, "PLAYLISTS"), "NODE", Type="0", Name="ROOT"), 0)
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)
    return len(files)
