"""Say what is wrong with export.pdb and build a repaired version of it.

The repair changes as little as possible. No row is moved or rewritten as a whole. It only
  * links disconnected pages back into their table,
  * switches off rows that are unreadable, outdated or point at tracks that are gone,
  * corrects numbers: row counters, track numbers used twice, playlist positions, song count.
"""
from __future__ import annotations

import os
import shutil
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import pdb as P
from .library import Finding, Library, count, path_key, rekordbox_dir

LISTS = {P.TRACKS: "track list", P.PLAYLISTS: "playlist tree", P.ENTRIES: "playlist contents"}


@dataclass
class Report:
    findings: list = field(default_factory=list)   # the serious ones first
    fixed: bytes = b""                             # repaired export.pdb, empty if there is none
    refused: str = ""                              # why a damaged library cannot be repaired
    leftover: int = 0                              # recovered tracks that the repair cannot add

    @property
    def damaged(self) -> bool:
        return any(f.serious for f in self.findings)


def examine(lib: Library) -> Report:
    report = Report()
    found = _describe(lib) + lib.findings
    report.findings = sorted(found, key=lambda f: not f.serious)
    if lib.data:
        try:
            fixed = rebuild(lib)
            report.fixed = fixed if fixed != lib.data else b""
        except ValueError as error:
            report.refused = str(error)
    report.leftover = sum(t.recovered and t.row is None for t in lib.tracks.values())
    return report


def _describe(lib: Library) -> list:
    db, found = lib.db, []

    def add(number, noun, text, serious=True):
        if number:
            found.append(Finding(f"{count(number, noun)} {text}", serious))

    if not lib.data:
        return found
    if not db.header_ok:
        found.append(Finding("The header of export.pdb is destroyed"))
    if db.cut_off:
        found.append(Finding("export.pdb ends in the middle of a page"))
    for table in sorted(db.broken):
        found.append(Finding(f"The {LISTS.get(table, P.NAMES.get(table, 'settings') + ' list')} "
                             "breaks off before its end"))
    for table, pages in sorted(db.lost_pages.items()):
        if table in db.chains and table not in db.broken:
            name = LISTS.get(table, P.NAMES.get(table, "settings") + " list")
            add(len(pages), "page", f"cut out of the {name}")
    add(sum(t.recovered for t in lib.tracks.values()), "track", "missing from the track list")
    add(len(db.impossible), "page", "with an impossible row counter")
    add(len(db.unreadable), "page", "overwritten with garbage")
    add(len(db.bad_rows), "row", "that cannot be read")

    shared = {}
    for track in lib.tracks.values():
        if track.row:
            shared.setdefault(track.row.data["id"], []).append(track.id)
    add(sum(ident is not None and ident != row.data["track"]
            and len(shared.get(row.data["track"], ())) > 1 for row, ident in lib.entries),
        "playlist entry", "opening the wrong track")
    add(sum(ident is None for _, ident in lib.entries), "playlist entry", "without a track", False)
    add(sum(p.live != p.counted and not p.impossible for p in db.pages.values() if not p.is_index),
        "page", "with a wrong row counter", False)
    at, live = P.song_count_offset(lib.data, db), len(db.select(P.TRACKS, P.LIVE))
    if at is not None and P.u32(lib.data, at) != live:
        found.append(Finding(f"Song count says {P.u32(lib.data, at):,} instead of {live:,}", False))
    return found


# --- building the repaired file -----------------------------------------------------------

def _put16(buf, offset: int, value: int) -> None:
    struct.pack_into("<H", buf, offset, value)


def _put32(buf, offset: int, value: int) -> None:
    struct.pack_into("<I", buf, offset, value)


def _index_page(size: int, number: int, table: int) -> bytes:
    page = bytearray(size)
    slots = (size - 0x3C - 20) // 4
    struct.pack_into("<2I", page, 4, number, table)
    page[0x1B] = 0x64
    struct.pack_into("<4H4I2H", page, 0x20, 0x1FFF, 0x1FFF, slots, 0,
                     number, P.NO_PAGE, P.NO_PAGE, 0, 0, 0x1FFF)
    struct.pack_into(f"<{slots}I", page, 0x3C, *[0x1FFFFFF8] * slots)
    return bytes(page)


def rebuild(lib: Library) -> bytes:
    """The repaired export.pdb. Returns the same bytes when there is nothing to repair."""
    db, size = lib.db, lib.db.page_size
    if not db.rows.get(P.TRACKS):
        raise ValueError("export.pdb holds no readable track")
    if not db.header_ok:
        raise ValueError("The header of export.pdb is destroyed")
    off = set(db.bad_rows)      # rows to switch off, as (page, slot)
    values = {}                 # file offset -> corrected 32-bit number

    # Tracks: every track keeps one row, numbers become unique.
    owner = {t.row.offset: t for t in lib.tracks.values() if t.row}
    by_path = {path_key(t.path): t.id for t in lib.tracks.values()}
    means, expected_tracks = {}, set()          # number in the repaired file -> track id
    for row in db.select(P.TRACKS, P.LIVE, P.LOST):
        track, number = owner.get(row.offset), row.data["id"]
        if track is None and (row.state == P.LOST or number in means):
            off.add((row.page, row.slot))
            continue
        if track and track.id != number:
            number = values[row.offset + 0x48] = track.id
        means[number] = by_path[path_key(row.data["path"])]
        expected_tracks.add((number, row.data["path"]))

    # Playlist entries: right track, positions without gaps, nothing that leads nowhere.
    lists, listed = {}, set()
    for row, ident in lib.entries:
        listed.add((row.page, row.slot))
        if ident is None or lib.tracks[ident].row is None:
            off.add((row.page, row.slot))
        else:
            lists.setdefault(row.data["playlist"], []).append((row, ident))
    off |= {(r.page, r.slot) for r in db.select(P.ENTRIES, P.LIVE, P.LOST)} - listed
    expected_entries = set()
    for number, rows in lists.items():
        for position, (row, ident) in enumerate(rows, 1):
            if row.data["index"] != position:
                values[row.offset] = position
            if means.get(row.data["track"]) != ident:
                values[row.offset + 4] = ident
            expected_entries.add((number, position, values.get(row.offset + 4, row.data["track"])))

    # Everything else: the first row with a number wins, it is the linked or newest one.
    for table, rows in db.rows.items():
        seen = set()
        for row in rows if table not in (P.TRACKS, P.ENTRIES) else ():
            r = row.data
            key = (r["playlist"], r["index"]) if table == P.HISTORY_ENTRIES else r["id"]
            if key in seen:
                off.add((row.page, row.slot))
            seen.add(key)
    for table, pages in db.lost_pages.items():
        if table not in P.DECODERS and table not in db.broken:
            off |= {(number, slot) for number in pages for slot, _, live in
                    P.page_slots(lib.data[number * size:(number + 1) * size]) if live}
    folders = {r.data["id"] for r in db.select(P.PLAYLISTS, P.LIVE, P.LOST) if r.data["folder"]}
    expected_lists = set()
    for row in db.select(P.PLAYLISTS, P.LIVE, P.LOST):
        if (row.page, row.slot) not in off:
            parent = lib.nodes[row.data["id"]].parent
            if parent != row.data["parent"]:
                parent = values[row.offset] = parent if parent in folders else 0
            expected_lists.add((row.data["id"], parent, row.data["name"]))

    buf = bytearray(lib.data) + bytes(-len(lib.data) % size)
    for offset, value in values.items():
        _put32(buf, offset, value)
    for number in db.unreadable:                # nothing links to these any more
        buf[number * size:(number + 1) * size] = bytes(size)
    _set_rows(db, buf, off)
    _link_pages(db, buf)
    at = P.song_count_offset(lib.data, db)
    if at is not None:
        _put32(buf, at, len(expected_tracks))
    if buf == lib.data:
        return lib.data
    _put32(buf, 0x14, max([P.u32(buf, 0x14)] + [p.stamp for p in db.pages.values()]) + 1)

    after = P.parse(bytes(buf))
    if not (after.structure_ok
            and all(p.live == p.counted for p in after.pages.values() if not p.is_index)
            and expected_tracks == {(r.data["id"], r.data["path"]) for r in after.select(P.TRACKS, P.LIVE)}
            and expected_entries == {(r.data["playlist"], r.data["index"], r.data["track"])
                                     for r in after.select(P.ENTRIES, P.LIVE)}
            and expected_lists == {(r.data["id"], r.data["parent"], r.data["name"])
                                   for r in after.select(P.PLAYLISTS, P.LIVE)}):
        raise ValueError("The repaired library did not pass the final check")
    return bytes(buf)


def _set_rows(db: P.Pdb, buf: bytearray, off: set) -> None:
    """Switch rows off the way rekordbox deletes them and correct the row counters."""
    size, changed = db.page_size, set()
    for number, slot in off:
        group, bit = divmod(slot, 16)
        offset = (number + 1) * size - group * 0x24 - 4
        _put16(buf, offset, P.u16(buf, offset) & ~(1 << bit))
        changed.add(number)
    for page in db.pages.values():
        if page.is_index:
            continue
        start = page.index * size
        live = page.live
        if page.index in changed:
            live = sum(on for _, _, on in P.page_slots(buf[start:start + size]))
        if live != page.counted or page.impossible or page.index in changed:
            flags = P.DATA if live == page.slots else P.DATA_WITH_DELETED
            _put32(buf, start + 0x18, page.slots | live << 13 | flags << 24)


def _link_pages(db: P.Pdb, buf: bytearray) -> None:
    """Put disconnected pages back in their place and rebuild broken chains."""
    size = db.page_size
    linked = {n for chain in db.chains.values() for n in chain}
    empties = {empty for table, (empty, _, _) in db.tables.items() if table not in db.broken}
    spare = max(P.u32(buf, 0x0C), db.page_count, *(empty + 1 for empty in empties)) \
        if empties else max(P.u32(buf, 0x0C), db.page_count)
    if spare > db.page_count + 1000:            # the header itself holds garbage
        spare = db.page_count + 1
    for n in range(P.u32(buf, 8)):
        table, empty, first, _ = struct.unpack_from("<4I", buf, 0x1C + 16 * n)
        lost = sorted(db.lost_pages.get(table, []))
        if table not in db.broken and not lost:
            continue
        chain = list(db.chains[table])
        if not chain or not db.pages[chain[0]].is_index:
            heads = [p.index for p in db.pages.values()
                     if p.is_index and p.table == table and p.index not in linked]
            if heads:
                head = heads[0]
            else:
                head = first
                if not 0 < first < db.page_count or first in db.pages or first in empties:
                    head, spare = spare, spare + 1
                    buf.extend(bytes(max(0, (head + 1) * size - len(buf))))
                buf[head * size:(head + 1) * size] = _index_page(size, head, table)
            chain.insert(0, head)
        for page in lost:
            before = max((i for i, number in enumerate(chain) if number < page), default=0)
            chain.insert(before + 1, page)

        blank = not any(buf[empty * size:(empty + 1) * size])
        if table in db.broken and (not 0 < empty < spare or empty in empties or not blank):
            empty, spare = spare, spare + 1
        empties.add(empty)
        for here, after in zip(chain, chain[1:] + [empty]):
            _put32(buf, here * size + 0x0C, after)
        _put32(buf, chain[0] * size + 0x2C, chain[1] if len(chain) > 1 else P.NO_PAGE)
        struct.pack_into("<4I", buf, 0x1C + 16 * n, table, empty, chain[0], chain[-1])
    if db.broken:
        _put32(buf, 0x0C, spare)


# --- writing it to the drive --------------------------------------------------------------

def _write(file: Path, old: bytes, new: bytes, size: int) -> None:
    """Overwrite only the pages that differ, the header last. Needs no free space."""
    with open(file, "r+b") as handle:
        for start in [*range(size, len(new), size), 0]:
            page = new[start:start + size]
            if page != old[start:start + size]:
                handle.seek(start)
                handle.write(page)
        handle.truncate(len(new))
        handle.flush()
        os.fsync(handle.fileno())
    if file.read_bytes() != new:
        raise OSError("The drive did not store the library correctly")


def apply(lib: Library, fixed: bytes, backups: Path) -> Path:
    """Back up the library to the computer, then write the repaired one. Returns the backup."""
    if len(fixed) < len(lib.data) or not P.parse(fixed).structure_ok:
        raise ValueError("There is no repaired library to write")
    folder = rekordbox_dir(lib.root)
    target = folder / "export.pdb"
    if target.read_bytes() != lib.data:
        raise ValueError("The library on the drive has changed since the scan. Scan it again")
    backup = Path(backups) / time.strftime("%Y-%m-%d %H-%M-%S")
    shutil.copytree(folder, backup)
    if (backup / "export.pdb").read_bytes() != lib.data:
        raise ValueError("The backup does not match the drive, so nothing was changed")
    try:
        _write(target, lib.data, fixed, lib.db.page_size)
    except OSError as error:
        try:
            _write(target, b"", lib.data, lib.db.page_size)
        except OSError:
            raise ValueError(f"The drive failed while writing. The old library is safe in {backup}") from error
        raise ValueError("The drive could not be written, so the old library was put back") from error
    (folder / "brokendb").unlink(missing_ok=True)
    return backup
