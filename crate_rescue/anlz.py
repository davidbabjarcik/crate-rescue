"""Reader for the analysis files (ANLZ0000.DAT and .EXT): beat grid, cue points, audio path."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Cue:
    hot: int                    # 0 = memory cue, 1 to 8 = hot cue A to H
    start: int                  # milliseconds
    end: int | None = None      # set for loops
    name: str = ""
    color: tuple | None = None


@dataclass
class Analysis:
    path: str = ""
    grid: list = field(default_factory=list)    # (seconds, bpm, beat in the bar) at tempo changes
    cues: list = field(default_factory=list)


def _u16(data, offset):
    return struct.unpack_from(">H", data, offset)[0]


def _u32(data, offset):
    return struct.unpack_from(">I", data, offset)[0]


def _sections(data: bytes, start: int, end: int):
    while start + 12 <= end:
        size = _u32(data, start + 8)
        if size < 12 or start + size > end:
            return
        yield data[start:start + 4], start, _u32(data, start + 4), size
        start += size


def _cue(data: bytes, at: int, size: int, extended: bool) -> Cue:
    kind, start, end = ((data[at + 16], _u32(data, at + 20), _u32(data, at + 24)) if extended
                        else (data[at + 28], _u32(data, at + 32), _u32(data, at + 36)))
    name, color = "", None
    if extended and size >= 48:
        length = _u32(data, at + 40)
        if 44 + length <= size:
            name = data[at + 44:at + 44 + length].decode("utf-16-be", "replace").rstrip("\x00")
            rgb = tuple(data[at + 45 + length:at + 48 + length])
            color = rgb if 48 + length <= size and any(rgb) else None
    loop = kind == 2 and start < end < 0xFFFFFFFF
    return Cue(_u32(data, at + 12), start, end if loop else None, name, color)


def parse(data: bytes, into: Analysis) -> None:
    """Add everything readable in one analysis file. Damaged sections are skipped."""
    if data[:4] != b"PMAI":
        return
    cues = {(c.hot, c.start): c for c in into.cues}
    for tag, at, head, size in _sections(data, _u32(data, 4), len(data)):
        try:
            if tag == b"PPTH" and not into.path:
                length = _u32(data, at + 12)
                into.path = data[at + 16:at + 16 + length].decode("utf-16-be", "replace").rstrip("\x00")
            elif tag == b"PQTZ" and not into.grid:
                last = None
                for n in range(min(_u32(data, at + 20), (size - head) // 8)):
                    beat, tempo, time = struct.unpack_from(">HHI", data, at + head + 8 * n)
                    if tempo and tempo != last:
                        into.grid.append((time / 1000, tempo / 100, beat))
                        last = tempo
            elif tag in (b"PCOB", b"PCO2"):
                extended = tag == b"PCO2"
                for name, start, _, length in _sections(data, at + head, at + size):
                    if name == (b"PCP2" if extended else b"PCPT"):
                        cue = _cue(data, start, length, extended)
                        if extended or (cue.hot, cue.start) not in cues:
                            cues[cue.hot, cue.start] = cue
        except (struct.error, IndexError):
            continue
    into.cues = sorted(cues.values(), key=lambda c: (c.hot, c.start))


def read(dat: Path) -> Analysis:
    """Read ANLZ0000.DAT and the .EXT file next to it. Missing files give an empty result."""
    result = Analysis()
    for file in (dat, dat.with_suffix(".EXT")):
        try:
            data = file.read_bytes()
        except OSError:
            continue
        if len(data) >= 12:
            parse(data, result)
    return result
