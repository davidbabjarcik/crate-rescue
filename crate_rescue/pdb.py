"""Damage-tolerant reader for export.pdb, the library that rekordbox writes to USB drives.

The file is a list of 4096-byte pages and every table is a chain of pages. Each page also
carries its own number, table type and row directory. Rows can therefore be read even when
the chain is cut, the file header is destroyed or some pages are lost.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

PAGE_SIZE = 4096
HEAP = 0x28                 # rows start here, after the page header
NO_PAGE = 0x03FFFFFF

TRACKS, GENRES, ARTISTS, ALBUMS, LABELS, KEYS = range(6)
PLAYLISTS, ENTRIES = 7, 8
HISTORIES, HISTORY_ENTRIES, ARTWORK, SUMMARY = 11, 12, 13, 19

NAMES = {TRACKS: "tracks", GENRES: "genres", ARTISTS: "artists", ALBUMS: "albums",
         LABELS: "labels", KEYS: "keys", PLAYLISTS: "playlists", ENTRIES: "playlist entries",
         HISTORIES: "play histories", HISTORY_ENTRIES: "play history entries",
         ARTWORK: "artwork"}

LIVE, LOST, DELETED = "live", "lost", "deleted"   # lost = live row on a disconnected page
INDEX_FLAG, DATA, DATA_WITH_DELETED = 0x40, 0x24, 0x34


def u16(data, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def u32(data, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def read_string(page, offset: int) -> str:
    """Decode a DeviceSQL string. Raises ValueError when it does not fit the page."""
    if not 0 <= offset < len(page):
        raise ValueError("string outside the page")
    kind = page[offset]
    if kind & 1:
        end = offset + (kind >> 1)
        if kind < 3 or end > len(page):
            raise ValueError("bad short string")
        return bytes(page[offset + 1:end]).decode("ascii", "replace")
    if kind not in (0x40, 0x90):
        raise ValueError("unknown string type")
    total = u16(page, offset + 1)
    if total < 4 or offset + total > len(page):
        raise ValueError("bad long string")
    text = bytes(page[offset + 4:offset + total])
    if kind == 0x40:
        return text.decode("ascii", "replace")
    return text.decode("utf-16-le", "replace").rstrip("\x00")


# Row decoders take a page and the row's offset in it and return a dict.
# They raise ValueError, IndexError or struct.error for rows that make no sense.

def _track(p, o):
    if u16(p, o) != 0x24:
        raise ValueError("not a track row")

    def text(slot):
        start = u16(p, o + 0x5E + 2 * slot)
        try:
            return read_string(p, o + start) if start else ""
        except (ValueError, struct.error):
            return ""

    row = dict(
        id=u32(p, o + 0x48), sample_rate=u32(p, o + 0x08), size=u32(p, o + 0x10),
        key_id=u32(p, o + 0x20), bitrate=u32(p, o + 0x30), tempo=u32(p, o + 0x38),
        genre_id=u32(p, o + 0x3C), album_id=u32(p, o + 0x40), artist_id=u32(p, o + 0x44),
        year=u16(p, o + 0x50), duration=u16(p, o + 0x54), rating=p[o + 0x59],
        analysis=text(14), comment=text(16), title=text(17), path=text(20))
    if not row["id"] or not row["path"].startswith("/"):
        raise ValueError("track without a number or file path")
    return row


def _named(p, o):
    return dict(id=u32(p, o), name=read_string(p, o + 4))


def _key(p, o):
    return dict(id=u32(p, o), name=read_string(p, o + 8))


def _artist(p, o):
    kind = u16(p, o)
    if kind not in (0x60, 0x64):
        raise ValueError("not an artist row")
    name = u16(p, o + 0x0A) if kind == 0x64 else p[o + 9]
    return dict(id=u32(p, o + 4), name=read_string(p, o + name))


def _album(p, o):
    kind = u16(p, o)
    if kind not in (0x80, 0x84):
        raise ValueError("not an album row")
    name = u16(p, o + 0x16) if kind == 0x84 else p[o + 0x15]
    return dict(id=u32(p, o + 0x0C), name=read_string(p, o + name))


def _playlist(p, o):
    folder = u32(p, o + 16)
    row = dict(parent=u32(p, o), order=u32(p, o + 8), id=u32(p, o + 12), folder=bool(folder),
               name=read_string(p, o + 20))
    if not row["id"] or folder > 1:
        raise ValueError("not a playlist row")
    return row


def _entry(p, o):
    row = dict(index=u32(p, o), track=u32(p, o + 4), playlist=u32(p, o + 8))
    if not row["track"] or not row["playlist"] or row["index"] > 1_000_000:
        raise ValueError("not a playlist entry")
    return row


def _history_entry(p, o):
    row = dict(track=u32(p, o), playlist=u32(p, o + 4), index=u32(p, o + 8))
    if not row["track"] or not row["playlist"] or row["index"] > 1_000_000:
        raise ValueError("not a history entry")
    return row


DECODERS = {
    TRACKS: _track, GENRES: _named, ARTISTS: _artist, ALBUMS: _album, LABELS: _named,
    KEYS: _key, PLAYLISTS: _playlist, ENTRIES: _entry, HISTORIES: _named,
    HISTORY_ENTRIES: _history_entry, ARTWORK: _named,
}


@dataclass(slots=True)
class Row:
    table: int
    page: int
    slot: int
    offset: int          # position in the file
    state: str
    data: dict


@dataclass(slots=True)
class Page:
    index: int
    table: int
    next: int
    stamp: int           # number of the save that last changed the page
    flags: int
    slots: int           # row slots, deleted ones included
    counted: int         # live rows according to the page header
    live: int = 0        # live rows according to the row directory

    @property
    def is_index(self) -> bool:
        return bool(self.flags & INDEX_FLAG)

    @property
    def impossible(self) -> bool:
        """The header holds values that a sound library never contains."""
        return not self.is_index and (self.counted > max(self.slots, 1) * 2
                                      or self.flags not in (DATA, DATA_WITH_DELETED))


@dataclass
class Pdb:
    page_size: int = PAGE_SIZE
    page_count: int = 0
    header_ok: bool = False
    cut_off: bool = False
    tables: dict = field(default_factory=dict)      # table -> (empty candidate, first, last)
    pages: dict = field(default_factory=dict)       # number -> Page
    chains: dict = field(default_factory=dict)      # table -> [page numbers]
    broken: set = field(default_factory=set)        # tables whose chain does not reach its end
    lost_pages: dict = field(default_factory=dict)  # table -> [disconnected pages with live rows]
    unreadable: list = field(default_factory=list)  # numbers of pages that hold garbage
    bad_rows: list = field(default_factory=list)    # live rows that cannot be decoded
    rows: dict = field(default_factory=dict)        # table -> [Row]

    def select(self, table: int, *states: str) -> list:
        return [r for r in self.rows.get(table, ()) if r.state in states]

    @property
    def impossible(self) -> list:
        return [p for p in self.pages.values() if p.impossible]

    @property
    def structure_ok(self) -> bool:
        return (self.header_ok and not self.cut_off and not self.broken and not self.unreadable
                and not self.bad_rows and not self.impossible
                and not any(self.lost_pages.values()))


def page_slots(page):
    """Yield (slot, row offset in the page, live) for every row slot of a data page."""
    size = len(page)
    count = min(u16(page, 0x18) & 0x1FFF, (size - HEAP) // 2)
    for slot in range(count):
        group, bit = divmod(slot, 16)
        base = size - group * 0x24
        position = base - 6 - 2 * bit
        if position < HEAP:
            return
        yield slot, HEAP + u16(page, position), bool(u16(page, base - 4) >> bit & 1)


def _read_page(data, index: int, size: int) -> Page | None:
    start = index * size
    if u32(data, start) or u32(data, start + 4) != index or u32(data, start + 8) >= 64:
        return None
    packed = u32(data, start + 0x18)
    return Page(index=index, table=u32(data, start + 8), next=u32(data, start + 0x0C),
                stamp=u32(data, start + 0x10), flags=packed >> 24, slots=packed & 0x1FFF,
                counted=packed >> 13 & 0x7FF)


def parse(data: bytes, decoders: dict = DECODERS) -> Pdb:
    """Read everything readable. Pass no decoders to check only the structure."""
    db = Pdb()
    if len(data) < PAGE_SIZE:
        db.cut_off = True
        return db

    size, count = u32(data, 4), u32(data, 8)
    if u32(data, 0) == 0 and size in (512, 1024, 2048, 4096, 8192) and 0 < count <= 64:
        db.header_ok, db.page_size = True, size
        for n in range(count):
            table, empty, first, last = struct.unpack_from("<4I", data, 0x1C + 16 * n)
            db.tables[table] = (empty, first, last)
    size = db.page_size
    db.page_count = len(data) // size
    db.cut_off = bool(len(data) % size)

    blank = bytes(size)
    for index in range(1, db.page_count):
        page = _read_page(data, index, size)
        if page:
            db.pages[index] = page
        elif data[index * size:(index + 1) * size] != blank:
            db.unreadable.append(index)

    for table, (empty, first, last) in db.tables.items():
        chain, seen, current = [], set(), first
        while current in db.pages and current not in seen and db.pages[current].table == table:
            seen.add(current)
            chain.append(current)
            if current == last:
                break
            current = db.pages[current].next
        db.chains[table] = chain
        if not chain or chain[-1] != last or db.pages[last].next != empty:
            db.broken.add(table)

    linked = {number for chain in db.chains.values() for number in chain}
    for page in db.pages.values():
        if page.is_index:
            continue
        start = page.index * size
        raw = data[start:start + size]
        decode = decoders.get(page.table)
        state = LIVE if page.index in linked else LOST
        for slot, offset, live in page_slots(raw):
            page.live += live
            if decode is None or not (live or page.table == TRACKS):
                continue
            try:
                row = decode(raw, offset)
            except (ValueError, IndexError, struct.error):
                if live:
                    db.bad_rows.append((page.index, slot))
                continue
            db.rows.setdefault(page.table, []).append(
                Row(page.table, page.index, slot, start + offset, state if live else DELETED, row))
        if state == LOST and page.live:
            db.lost_pages.setdefault(page.table, []).append(page.index)

    # linked rows in chain order first, then everything else with the newest save first
    for table, rows in db.rows.items():
        order = {number: n for n, number in enumerate(db.chains.get(table, ()))}
        rows.sort(key=lambda r: (0, order[r.page], r.slot) if r.state == LIVE
                  else (1, -db.pages[r.page].stamp, r.slot))
    return db


def song_count_offset(data: bytes, db: Pdb) -> int | None:
    """Position of the song count that players show on their info screen."""
    for number in reversed(db.chains.get(SUMMARY, [])):
        if db.pages[number].is_index:
            continue
        start = number * db.page_size
        for _, offset, live in page_slots(data[start:start + db.page_size]):
            if live and u16(data, start + offset) == 0x0280:
                return start + offset + 4
    return None
