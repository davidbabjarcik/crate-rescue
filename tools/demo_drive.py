"""Build a made-up, damaged rekordbox drive to try the app on and to take screenshots.

    python tools/demo_drive.py <empty folder>
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import fakeusb as F  # noqa: E402

FIRST = "Nova Lumen Halden Marlo Tessa Orsk Kite Vera Odd Silas Runa Ivo Mira Bastian Cleo Joren".split()
LAST = "Kern Drift Voss Vint Harbour Rue Season Lund Marek Quill Fenn Aster Bloom Tarn Reyes Holt".split()
ONE = "Night Cold Paper Low Signal Vinyl Glass Slow Red Open Tunnel Salt First Echo North Soft Copper Late".split()
TWO = "Shift Harbour Lanterns Tide Fire Ghost Road Voltage Meridian Window Vision Air Light Park Machine Garden".split()
MIX = ["Original Mix", "Extended Mix", "Club Edit", "Dub", "Instrumental", "Remix"]
TREE = {"Club nights": ["Warm up", "Peak time", "Closing", "After hours", "Rooftop sets"],
        "Weddings": ["Arrival", "Dinner", "First dance", "Party", "Slow songs"],
        "Radio show": ["January", "February", "March", "April", "May"],
        "Festival": ["Main stage", "Second stage", "Sunrise"],
        "": ["New arrivals", "Classics", "Tools and loops", "To sort"]}
KEYS = "Am C Em G Bm D Fm Ab Cm Eb Gm Bb".split()


def build(root: Path, songs: int = 2160) -> Path:
    rng = random.Random(7)
    artists = [f"{a} {b}" for a in FIRST for b in LAST][:songs // 9]
    rng.shuffle(artists)
    rows = {0: [], 2: [F.artist(i, a) for i, a in enumerate(artists, 1)], 7: [], 8: [],
            5: [F.key(i, k) for i, k in enumerate(KEYS, 1)], 19: [F.summary(songs + 40)]}
    for n in range(1, songs + 1):
        artist = rng.randrange(len(artists)) + 1
        title = f"{rng.choice(ONE)} {rng.choice(TWO)} ({rng.choice(MIX)})"
        name = f"{artists[artist - 1]} - {title}"[:44] + ".mp3"
        folder = Path("Contents", artists[artist - 1], f"{n:04d}")
        (root / folder).mkdir(parents=True, exist_ok=True)
        size = rng.randint(400, 900)
        (root / folder / name).write_bytes(bytes(size))
        rows[0].append(F.track(n, title, artist, f"/{folder.as_posix()}/{name}", size, rng.randrange(12) + 1,
                               bpm=rng.choice((120, 122, 124, 125, 126, 128, 128, 130, 132, 140)),
                               seconds=rng.randint(170, 430)))
    number = 0
    for order, (folder, names) in enumerate(TREE.items()):
        parent = 0
        if folder:
            number = parent = number + 1
            rows[7].append(F.node(number, folder, 0, order, True))
        for position, name in enumerate(names):
            number += 1
            rows[7].append(F.node(number, name, parent, position + (0 if parent else 10)))
            picks = rng.sample(range(1, songs + 1), rng.randint(40, 190))
            rows[8] += [F.entry(i, t, number) for i, t in enumerate(picks, 1)]

    data = F.build_pdb(rows, None, rounds=30)
    pages = F.chain(data, 0)
    for first, last in ((131, 135), (62, 63)):      # the chain jumps over these pages
        data = F.put(data, pages[first - 1] * F.SIZE + 0x0C, pages[last + 1])
    for page in pages[98:101]:
        data = F.impossible_counter(data, page)
    (root / "PIONEER" / "rekordbox").mkdir(parents=True)
    (root / "PIONEER" / "rekordbox" / "export.pdb").write_bytes(data)
    return root


if __name__ == "__main__":
    print(build(Path(sys.argv[1])))
