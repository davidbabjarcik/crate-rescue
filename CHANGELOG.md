# Changelog

## 0.1.1 (2026-12-22)

### Added

- **Select all** and **Clear all** above the playlists tick or untick everything at once

### Fixed

- A copy that does not fit on the disk no longer leaves an empty folder behind

## 0.1.0 (2026-12-22)

The first release.

### Added

- Reads damaged rekordbox USB drives from `export.pdb`, `exportLibrary.db` and the audio files
- Finds tracks and playlists that are cut out of the library
- Map of the library file that shows every damaged place
- Copies playlists to folders, with file numbers, M3U8 playlists and complete file names
- Stores a track that is in several playlists only once on disks that support it
- Continues a stopped copy and lists everything that is missing
- Saves playlists, tags, cue points, loops and beat grids as rekordbox XML
- Repairs `export.pdb` after a backup and puts the old library back when writing fails
- Apps for Windows, macOS on Apple silicon and Intel, and Linux
