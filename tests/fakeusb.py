"""Builds a small synthetic rekordbox USB drive, and damages it, for tests and screenshots."""
from __future__ import annotations

import datetime
import struct
from pathlib import Path

SIZE = 4096
HEAP = 0x28
TYPES = (0, 1, 2, 3, 4, 5, 7, 8, 11, 12, 19)


# --- rows ---------------------------------------------------------------------------------

def text(value: str) -> bytes:
    if value.isascii() and len(value) <= 126:
        return bytes([2 * len(value) + 3]) + value.encode()
    data = value.encode("utf-16-le")
    return b"\x90" + struct.pack("<H", len(data) + 4) + b"\x00" + data


def track(tid, title, artist_id, path, size=1000, key_id=1, analysis="", bpm=0, seconds=200):
    strings = [""] * 21
    strings[14], strings[17] = analysis, title
    strings[19], strings[20] = path.rsplit("/", 1)[-1], path
    offsets, blob = [], b""
    for value in strings:
        encoded = text(value)
        if encoded[0] == 0x90:
            blob += bytes(-len(blob) % 4)
        offsets.append(0x88 + len(blob))
        blob += encoded
    fixed = bytearray(0x5E)
    struct.pack_into("<HHI", fixed, 0, 0x24, 0, 0x000C0700)
    for at, value in ((0x08, 44100), (0x10, size), (0x20, key_id), (0x30, 320),
                      (0x38, bpm * 100 or 12000 + tid * 50), (0x44, artist_id), (0x48, tid)):
        struct.pack_into("<I", fixed, at, value)
    struct.pack_into("<H", fixed, 0x54, seconds)
    return bytes(fixed) + struct.pack("<21H", *offsets) + blob


def artist(aid, name):
    return struct.pack("<HHIBB", 0x60, 0, aid, 3, 10) + text(name)


def key(kid, name):
    return struct.pack("<II", kid, kid) + text(name)


def node(nid, name, parent=0, order=0, folder=False):
    return struct.pack("<5I", parent, 0, order, nid, int(folder)) + text(name)


def entry(index, tid, pid):
    return struct.pack("<3I", index, tid, pid)


def summary(songs):
    return struct.pack("<HHI", 0x0280, 0, songs) + bytes(24)


# --- pages --------------------------------------------------------------------------------

def data_page(index, table, following, rows):
    page = bytearray(SIZE)
    used, count = 0, len(rows)
    for slot, row in enumerate(rows):
        group, bit = divmod(slot, 16)
        base = SIZE - group * 0x24
        page[HEAP + used:HEAP + used + len(row)] = row
        struct.pack_into("<H", page, base - 6 - 2 * bit, used)
        mask = struct.unpack_from("<H", page, base - 4)[0] | 1 << bit
        struct.pack_into("<H", page, base - 4, mask)
        used += (len(row) + 3) & ~3
    free = SIZE - HEAP - used - 2 * count - 4 * -(-count // 16)
    struct.pack_into("<6I", page, 0, 0, index, table, following, 1, 0)
    struct.pack_into("<IHH", page, 0x18, count | count << 13 | 0x24 << 24, free, used)
    return page


def index_page(index, table, following, has_data):
    page = bytearray(SIZE)
    struct.pack_into("<6I", page, 0, 0, index, table, following, 1, 0)
    page[0x1B] = 0x64
    struct.pack_into("<4H4I2H", page, 0x20, 0x1FFF, 0x1FFF, 1004, 0, index,
                     following if has_data else 0x03FFFFFF, 0x03FFFFFF, 0, 0, 0x1FFF)
    struct.pack_into("<1004I", page, 0x3C, *[0x1FFFFFF8] * 1004)
    return page


def split(rows, per_page):
    """Spread rows over pages, as many as fit when per_page is None."""
    chunks, room = [], 0
    for row in rows:
        need = ((len(row) + 3) & ~3) + 3            # the row and its place in the row directory
        if not chunks or len(chunks[-1]) == per_page or need > room:
            chunks.append([])
            room = SIZE - HEAP - 4
        chunks[-1].append(row)
        room -= need
    return chunks


def build_pdb(rows: dict, per_page: int | None = 8, rounds: int = 1) -> bytes:
    """rows: table number -> list of packed rows.

    With several rounds the pages of the tables alternate, like on a drive that grew over the years.
    """
    chunks = {table: split(rows.get(table, []), per_page) for table in TYPES}
    number, numbers = 1, {}
    for table in TYPES:
        numbers[table] = [number]
        number += 1
    for n in range(rounds):
        for table in TYPES:
            total = len(chunks[table])
            for _ in range(total * n // rounds, total * (n + 1) // rounds):
                numbers[table].append(number)
                number += 1
    pages, directory = {}, []
    for table in TYPES:                     # every table gets one blank page to grow into
        own, empty, number = numbers[table], number, number + 1
        pages[own[0]] = index_page(own[0], table, (own + [empty])[1], len(own) > 1)
        for n, chunk in enumerate(chunks[table], 1):
            pages[own[n]] = data_page(own[n], table, (own + [empty])[n + 1], chunk)
        directory.append((table, empty, own[0], own[-1]))
    head = bytearray(SIZE)
    struct.pack_into("<7I", head, 0, 0, SIZE, len(directory), number, 1, 2, 0)
    for n, item in enumerate(directory):
        struct.pack_into("<4I", head, 0x1C + 16 * n, *item)
    return bytes(head) + b"".join(bytes(pages.get(i, bytes(SIZE))) for i in range(1, number))


# --- damage -------------------------------------------------------------------------------

def directory(data, table):
    """(offset of the table's directory entry, empty candidate, first page, last page)"""
    offset = 0x1C + 16 * TYPES.index(table)
    return (offset, *struct.unpack_from("<4I", data, offset)[1:])


def chain(data, table):
    """Page numbers of a table: the index page, then the data pages."""
    _, _, page, last = directory(data, table)
    pages = [page]
    while page != last:
        page = struct.unpack_from("<I", data, page * SIZE + 0x0C)[0]
        pages.append(page)
    return pages


def put(data, offset, value):
    data = bytearray(data)
    struct.pack_into("<I", data, offset, value)
    return bytes(data)


def cut_out(data, table, position):
    """Let the chain skip a page that still holds live rows."""
    pages = chain(data, table)
    return put(data, pages[position - 1] * SIZE + 0x0C, pages[position + 1])


def impossible_counter(data, page):
    """All rows deleted, one time too often: the counter wraps around into the flags."""
    data = bytearray(data)
    slots = struct.unpack_from("<I", data, page * SIZE + 0x18)[0] & 0x1FFF
    for group in range(-(-slots // 16)):
        struct.pack_into("<H", data, (page + 1) * SIZE - group * 0x24 - 4, 0)
    struct.pack_into("<I", data, page * SIZE + 0x18, slots | 2047 << 13 | 0x37 << 24)
    return bytes(data)


# --- a complete drive ---------------------------------------------------------------------

ARTISTS = ["Nova Kern", "Lumen Drift", "Řeka Zvuků"]
TITLES = ["Night Shift", "Cold Harbour", "Paper Lanterns", "Low Tide", "Signal Fire",
          "Vinyl Ghost", "Ranná hmla", "Glass Road", "Afterimage", "Slow Voltage",
          "Red Meridian", "Open Window", "Tunnel Vision", "Salt Air", "First Light",
          "Echo Park", "Northbound", "Soft Machine"]
PLAYLISTS = {  # id: (name, parent, order, is_folder, track ids)
    1: ("Club nights", 0, 0, True, []),
    2: ("Warm up", 1, 0, False, [1, 2, 3, 4, 5, 6]),
    3: ("Peak time", 1, 1, False, [7, 8, 9, 10, 11]),
    4: ("Closing", 1, 2, False, [12, 13, 2]),
    5: ("Wedding", 0, 1, False, [14, 15, 16]),
}


def path_of(number):
    return f"/Contents/{ARTISTS[number % 3]}/{TITLES[number - 1]}.mp3"


def standard_rows() -> dict:
    return {
        0: [track(n, title, n % 3 + 1, path_of(n), 1000 + n, analysis=f"/PIONEER/USBANLZ/P{n}/ANLZ0000.DAT")
            for n, title in enumerate(TITLES, 1)],
        2: [artist(i, a) for i, a in enumerate(ARTISTS, 1)],
        5: [key(1, "Am")],
        7: [node(i, name, parent, order, folder)
            for i, (name, parent, order, folder, _) in PLAYLISTS.items()],
        8: [entry(pos, tid, pid) for pid, (*_, ids) in PLAYLISTS.items()
            for pos, tid in enumerate(ids, 1)],
        19: [summary(len(TITLES))],
    }


def build_drive(root: Path, pdb: bytes | None = None) -> Path:
    root = Path(root)
    (root / "PIONEER" / "rekordbox").mkdir(parents=True, exist_ok=True)
    (root / "PIONEER" / "rekordbox" / "export.pdb").write_bytes(
        build_pdb(standard_rows()) if pdb is None else pdb)
    for n in range(1, len(TITLES) + 1):
        file = root / path_of(n).strip("/")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(bytes(1000 + n))
    return root


def id3(**frames) -> bytes:
    """The start of an MP3 file with a few tags."""
    body = b"".join(name.encode() + struct.pack(">IH", len(value.encode()) + 1, 0) + b"\x03" + value.encode()
                    for name, value in frames.items())
    return b"ID3\x04\x00\x00" + bytes([0, 0, len(body) >> 7, len(body) & 127]) + body


def build_onelibrary(root: Path, playlists: dict = PLAYLISTS) -> None:
    """exportLibrary.db with the standard tracks and the given playlists."""
    from pyrekordbox import OneLibrary
    from pyrekordbox.onelibrary import models as m

    path = root / "PIONEER" / "rekordbox" / "exportLibrary.db"
    path.touch()
    db = OneLibrary(path)
    m.Base.metadata.create_all(db.engine)
    when = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
    for number, title in enumerate(TITLES, 1):
        values = dict(content_id=number, title=title, path=path_of(number), fileName=f"{title}.mp3",
                      fileSize=1000 + number, fileType=1, bitrate=320, bpmx100=12800,
                      releaseDate=when, dateCreated=when, dateAdded=when)
        for column in m.Content.__table__.columns:      # nearly everything is NOT NULL
            if column.name not in values:
                values[column.name] = "" if "CHAR" in str(column.type).upper() else 0
        for link in [k for k in values if "_id" in k and k != "content_id"]:
            values[link] = None if m.Content.__table__.columns[link].nullable else 0
        db.session.add(m.Content(**values))
    for ident, (name, parent, order, folder, ids) in playlists.items():
        db.session.add(m.Playlist(playlist_id=ident, sequenceNo=order, name=name, attribute=int(folder),
                                  image_id=0, playlist_id_parent=parent))
        for position, number in enumerate(ids, 1):
            db.session.add(m.PlaylistContent(playlist_id=ident, content_id=number, sequenceNo=position))
    db.session.commit()
    db.close()
    db.engine.dispose()


def build_analysis(root: Path, number: int, tempo: int = 12800) -> None:
    """Analysis files with a beat grid, a memory cue, a loop and a named, coloured hot cue."""
    def section(tag, head, body, *values):
        fixed = b"".join(values)
        fixed += bytes(head - 12 - len(fixed))
        return tag + struct.pack(">II", head, head + len(body)) + fixed + body

    def file(*sections):
        body = b"".join(sections)
        return b"PMAI" + struct.pack(">II", 28, 28 + len(body)) + bytes(16) + body

    u16, u32 = (lambda v: struct.pack(">H", v)), (lambda v: struct.pack(">I", v))
    path = (path_of(number) + "\0").encode("utf-16-be")
    beats = b"".join(struct.pack(">HHI", n % 4 + 1, tempo, 25 + n * 469) for n in range(8))
    cues = b"".join(b"PCPT" + struct.pack(">II", 28, 56) + u32(0) + bytes(12) + bytes([kind]) + bytes(3)
                    + u32(start) + u32(end) + bytes(16)
                    for kind, start, end in ((1, 1500, 0xFFFFFFFF), (2, 3000, 5000)))
    name = "Drop\0".encode("utf-16-be")
    hot = (u32(1) + bytes([1, 0, 0, 0]) + u32(9000) + u32(0xFFFFFFFF) + bytes(12) + u32(len(name)) + name
           + bytes([0x22, 255, 160, 0]))
    hot = b"PCP2" + struct.pack(">II", 16, 12 + len(hot)) + hot
    folder = root / "PIONEER" / "USBANLZ" / f"P{number}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "ANLZ0000.DAT").write_bytes(file(
        section(b"PPTH", 16, path, u32(len(path))),
        section(b"PQTZ", 24, beats, u32(0), u32(0x80000), u32(8)),
        section(b"PCOB", 24, cues, u32(0), u16(0), u16(2), u32(0))))
    (folder / "ANLZ0000.EXT").write_bytes(file(section(b"PCO2", 20, hot, u32(1), u16(1), u16(0))))
