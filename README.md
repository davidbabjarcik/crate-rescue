<img src="assets/icon.png" width="96" alt="Crate Rescue logo">

# Crate Rescue

Reads a rekordbox USB drive with a damaged library, copies its music into folders that match your
playlists, and repairs the library. For Windows, macOS and Linux.

![The window with a damaged drive: a map of the library file with the damaged places marked in red, a list of what is wrong, the playlists and their tracks](docs/screenshots/library.png)

## When your drive stops working

1. Keep rekordbox closed. If it says "Device library is corrupted. Do you want to delete the device
   library?", choose **No**. If it offers to convert the drive to Device Library Plus, choose **No** too,
   because that replaces the newer library on the drive.
2. Start Crate Rescue, choose the drive and press **Scan drive**. Scanning reads the drive and
   changes nothing on it.
3. Tick the playlists you want. **Select all** and **Clear all** tick or untick everything at once.
4. Press **Copy to folders…** and choose a place on your computer.
5. With the music safe, press **Repair library…**, or export the playlists again from rekordbox to an
   empty drive.

![The start page with the drives that hold a rekordbox library](docs/screenshots/start.png)

If your computer offers to format the drive, the file system itself is damaged and Crate Rescue cannot
open it. Decline and use a file recovery program first. Crate Rescue also works with a copy of the
drive, use **Choose a folder…** for that.

## What it does

**Reads what is left.** It combines `export.pdb`, `exportLibrary.db` and the audio files on the drive.
Tracks and playlists that are cut out of the library are found as long as their data is still in the
file. If no library survives, the tracks are listed from the tags of the audio files.

**Copies playlists to folders.** Every playlist becomes a folder with its tracks in the right order.
You choose which playlists to copy.

**Brings playlists back into rekordbox.** It writes a rekordbox XML with playlists, tags, cue points,
loops, hot cue colours and beat grids.

**Repairs the library on the drive.** It corrects `export.pdb`, the library that most players read.

Crate Rescue works offline and sends nothing anywhere.

## Download

Get the file for your system from the [latest release](https://github.com/DavidBabjarcik/crate-rescue/releases/latest).

| System | File |
| --- | --- |
| Windows 10 and 11 | `CrateRescue-…-windows-x64.zip` |
| Mac with Apple silicon | `CrateRescue-…-macos-arm64.zip` |
| Mac with an Intel processor | `CrateRescue-…-macos-x64.zip` |
| Linux | `CrateRescue-…-linux-x64.tar.gz` |

The Mac apps are built last and can join a new release later than the others.

The apps are not signed, so your system asks before the first start.

**Windows.** Extract the zip and open `Crate Rescue.exe`. If Windows protects your PC, choose
**More info** and **Run anyway**.

**macOS.** Extract the zip and move `Crate Rescue.app` to Applications. Open it once, macOS blocks it.
Then open System Settings, Privacy & Security, scroll down and choose **Open Anyway**. You can also
allow it in Terminal:

```sh
xattr -dr com.apple.quarantine "/Applications/Crate Rescue.app"
```

When macOS asks whether the app may access files on a removable volume, allow it.

## The copy

![Copying the playlists with the remaining time and a Stop button](docs/screenshots/copying.png)

```text
SUNSET rescued/
  Club nights/
    Peak time/
      001 - Cleo Quill - Signal Machine (Remix).mp3
      002 - Odd Season - Slow Light (Original Mix).mp3
      Peak time.m3u8
  _In no playlist/
  _Not in the library/
  Crate Rescue playlists.xml
  Crate Rescue report.txt
```

- A track that is in several playlists shows up in every folder but takes space only once. This works
  on NTFS, APFS and most Linux disks. On exFAT and FAT32 every repeat is a full copy.
- rekordbox cuts file names on the drive at 48 characters. Crate Rescue completes them from the title
  and artist.
- Existing files are never overwritten. Copy to the same place again to continue a stopped copy.
- The report lists files that could not be copied and playlist entries whose track is gone. It is only
  written when something is missing.

## Playlists back in rekordbox

1. In rekordbox open Preferences, Advanced, Database. Under rekordbox xml set **Imported Library** to
   `Crate Rescue playlists.xml`.
2. In Preferences, View, Layout tick **rekordbox xml**. It then shows up in the tree on the left.
3. Right-click a playlist or folder there and choose **Import Playlist**.
4. Export the playlists to an empty, freshly formatted drive.

For tracks that are already in your collection, rekordbox keeps their current cue points. To replace
them, select the tracks under rekordbox xml and choose **Import To Collection**.

## The repair

![The question before a repair, with the advice to copy the music first](docs/screenshots/repair.png)

| Found in the library | What the repair does |
| --- | --- |
| Pages cut out of a list, so tracks or playlists vanish | Links them back in |
| A list that breaks off or has lost its first page | Rebuilds the chain of pages |
| Impossible or wrong row counters | Counts the rows again |
| Two tracks with one number, so a playlist opens the wrong track | Gives one of them a new number and corrects the playlist |
| Playlist entries without a track | Removes them and closes the gaps |
| Rows that are unreadable or there twice | Switches them off |
| A wrong song count | Corrects it |

Before it writes, Crate Rescue saves the old library to `Crate Rescue backups` in your Documents
folder. It then changes only the pages that need it, so a full drive is no problem, and reads the
result back. If the drive fails while writing, it puts the old library back.

It does not repair `exportLibrary.db`, the library for newer players, or the My Tag data in
`exportExt.pdb`. If the header of `export.pdb` is destroyed, you can still copy the music, but the
library cannot be repaired in place.

## How far it is tested

- Automated tests damage a made-up drive in many ways, repair it and compare the result.
- A copy of one large library that broke in use was repaired. rekordbox 6.8.7 and 7.2.13 called the
  damaged library corrupted, then opened the repaired one and showed all of its tracks.
- The USB drive that library came from was repaired too. rekordbox 7.2.13 opens it and shows all tracks.
- A repaired drive has not been tried on a player yet, and the XML has only been read back with
  pyrekordbox, not imported in rekordbox itself. Copy your music first and test the drive before a gig.

If something does not work, please open an [issue](https://github.com/DavidBabjarcik/crate-rescue/issues).
Do not attach your `export.pdb` to it, the file holds the names of all your tracks and playlists.

## Run from source

You need Python 3.11 or newer. On Windows you can double-click `run.bat`.

```sh
pip install -r requirements.txt
python main.py
```

To try the app without a broken drive, build one with made-up music:

```sh
python tools/demo_drive.py demo
python main.py demo
```

`python -m pytest` runs the tests and `python build.py` builds the app, it needs `pyinstaller`.

## Credits and licence

The layout of `export.pdb` is documented by [Deep Symmetry](https://djl-analysis.deepsymmetry.org/rekordbox-export-analysis/exports.html).
`exportLibrary.db` is opened with [pyrekordbox](https://github.com/dylanljones/pyrekordbox).

Crate Rescue is released under the [MIT licence](LICENSE). The licences of the components in the
downloadable apps are listed in [THIRD_PARTY.md](THIRD_PARTY.md). rekordbox is a trademark of
AlphaTheta Corporation. This project is not connected with it.
