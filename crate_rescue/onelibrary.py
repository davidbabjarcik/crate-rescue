"""Reader for exportLibrary.db (OneLibrary), the encrypted SQLite library for newer players."""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class OneList:
    id: int
    name: str
    parent: int
    folder: bool
    order: int
    paths: list = field(default_factory=list)   # track paths in order, None = deleted track


@dataclass
class OneLibraryData:
    tracks: dict = field(default_factory=dict)      # id -> dict with the same names as pdb rows
    playlists: dict = field(default_factory=dict)   # id -> OneList


TRACKS = """
SELECT c.content_id, c.path, c.title, a.name, l.name, g.name, k.name, c.djComment, c.bpmx100,
       c.length, c.bitrate, c.samplingRate, c.releaseYear, c.rating, c.fileSize,
       c.analysisDataFilePath
FROM content c
LEFT JOIN artist a ON a.artist_id = c.artist_id_artist
LEFT JOIN album l ON l.album_id = c.album_id
LEFT JOIN genre g ON g.genre_id = c.genre_id
LEFT JOIN "key" k ON k.key_id = c.key_id
"""
FIELDS = ("id", "path", "title", "artist", "album", "genre", "key", "comment", "tempo",
          "duration", "bitrate", "sample_rate", "year", "rating", "size", "analysis")
TEXT = {"path", "title", "artist", "album", "genre", "key", "comment", "analysis"}


def read(path: Path) -> OneLibraryData:
    """Read a temporary copy, so that SQLite never touches the drive. Raises on damage."""
    from pyrekordbox import OneLibrary
    from sqlalchemy import text

    result = OneLibraryData()
    folder = Path(tempfile.mkdtemp(prefix="crate-rescue-"))
    database = None
    try:
        for part in path.parent.glob(path.name + "*"):   # -wal holds the latest changes
            shutil.copyfile(part, folder / part.name)
        database = OneLibrary(folder / path.name)
        with database.engine.connect() as connection:
            def query(sql):
                return connection.execute(text(sql)).fetchall()

            for values in query(TRACKS):
                row = {name: value or ("" if name in TEXT else 0)
                       for name, value in zip(FIELDS, values)}
                result.tracks[row["id"]] = row
            for ident, parent, name, kind, order in query(
                    "SELECT playlist_id, playlist_id_parent, name, attribute, sequenceNo FROM playlist"):
                result.playlists[ident] = OneList(ident, name or "", parent or 0, kind == 1, order or 0)
            for ident, track in query("SELECT playlist_id, content_id FROM playlist_content "
                                      "ORDER BY playlist_id, sequenceNo"):
                if ident in result.playlists:
                    row = result.tracks.get(track)
                    result.playlists[ident].paths.append(row["path"] if row else None)
    finally:
        if database is not None:
            database.close()
            database.engine.dispose()
        shutil.rmtree(folder, ignore_errors=True)
    return result
