import random
import shutil

import pytest

from crate_rescue import export, library, pdb, repair
from tests import fakeusb as F

EXPECTED = {
    ("Club nights/" if parent else "") + name: [F.TITLES[t - 1] for t in ids]
    for name, parent, _, folder, ids in F.PLAYLISTS.values() if not folder
}


def playlists(lib):
    return {"/".join(lib.folder_path(n)): [lib.tracks[t].title for t in n.tracks]
            for n in lib.playlists}


def texts(report):
    return " | ".join(f.text for f in report.findings)


def pdb_file(root):
    return root / "PIONEER" / "rekordbox" / "export.pdb"


def check_repair(root, tmp_path, expected=EXPECTED):
    """Repair the drive, then read it again from export.pdb alone."""
    lib = library.load(root)
    report = repair.examine(lib)
    assert report.fixed, report.refused
    original = pdb_file(root).read_bytes()
    backup = repair.apply(lib, report.fixed, tmp_path / "backups")
    assert (backup / "export.pdb").read_bytes() == original
    (root / "PIONEER/rekordbox/exportLibrary.db").unlink(missing_ok=True)
    again = library.load(root)
    after = repair.examine(again)
    assert not after.damaged and not after.fixed, texts(after)
    assert playlists(again) == expected
    assert not any(t.recovered for t in again.tracks.values())
    return report


def test_healthy_drive(tmp_path):
    lib = library.load(F.build_drive(tmp_path))
    report = repair.examine(lib)
    assert not report.findings and not report.fixed and not report.refused
    assert len(lib.tracks) == len(F.TITLES) and not lib.unlisted
    assert lib.tracks[7].title == "Ranná hmla" and lib.tracks[1].key == "Am"
    assert playlists(lib) == EXPECTED


def broken_link(data):
    return F.put(data, F.chain(data, 0)[1] * F.SIZE + 0x0C, 9999)


def zeroed_index_page(data):
    start = F.chain(data, 8)[0] * F.SIZE
    return data[:start] + bytes(F.SIZE) + data[start + F.SIZE:]


def bad_directory(data):
    offset = F.directory(data, 7)[0]
    return F.put(F.put(F.put(data, offset + 4, 5000), offset + 8, 6000), offset + 12, 7000)


def cut_out_page(data):
    return F.cut_out(data, 0, 2)


@pytest.mark.parametrize("damage, message", [
    (broken_link, "track list breaks off"), (zeroed_index_page, "playlist contents breaks off"),
    (bad_directory, "playlist tree breaks off"), (cut_out_page, "1 page cut out of the track list")])
def test_damage_is_recovered_and_repaired(tmp_path, damage, message):
    root = F.build_drive(tmp_path / "usb", damage(F.build_pdb(F.standard_rows())))
    lib = library.load(root)
    assert playlists(lib) == EXPECTED
    report = check_repair(root, tmp_path)
    assert report.damaged and message in texts(report)


def test_impossible_counter_and_song_count(tmp_path):
    rows = F.standard_rows()
    rows[0] += [F.track(90 + n, f"Deleted {n}", 1, f"/Contents/gone {n}.mp3") for n in range(6)]
    data = F.build_pdb(rows)
    page = F.chain(data, 0)[-1]                     # tracks 17, 18 and the six deleted ones
    rows[0] = rows[0][:16] + rows[0][18:]
    data = F.build_pdb({**rows, 0: rows[0] + F.standard_rows()[0][16:]})
    root = F.build_drive(tmp_path / "usb", F.impossible_counter(data, page))
    report = check_repair(root, tmp_path)
    assert "1 page with an impossible row counter" in texts(report)
    assert "Song count says 18 instead of 16" in texts(report)


def test_two_tracks_with_one_number(tmp_path):
    """Seen on a damaged drive: a page is cut out and its track numbers were given away again."""
    rows = F.standard_rows()
    rows[0][11] = F.track(3, "Open Window", 1, F.path_of(12), 1012)     # number 3 is Paper Lanterns
    rows[8] = [F.entry(p, 3 if t == 12 else t, pid) for pid, (*_, ids) in F.PLAYLISTS.items()
               for p, t in enumerate(ids, 1)]
    root = F.build_drive(tmp_path / "usb", F.cut_out(F.build_pdb(rows), 0, 2))
    F.build_onelibrary(root)
    lib = library.load(root)
    assert playlists(lib) == EXPECTED
    assert sum(t.recovered for t in lib.tracks.values()) == 8
    report = check_repair(root, tmp_path)
    assert "1 playlist entry opening the wrong track" in texts(report)


def test_outdated_rows_do_not_come_back(tmp_path):
    """The cut-out page holds older rows of tracks that were exported again with new numbers."""
    rows = F.standard_rows()
    fresh = [F.track(100 + n, F.TITLES[n - 1], n % 3 + 1, F.path_of(n), 1000 + n) for n in range(9, 17)]
    rows[0] = rows[0][:16] + fresh + rows[0][16:]
    rows[8] = [F.entry(p, t + 100 if 9 <= t <= 16 else t, pid)
               for pid, (*_, ids) in F.PLAYLISTS.items() for p, t in enumerate(ids, 1)]
    root = F.build_drive(tmp_path / "usb", F.cut_out(F.build_pdb(rows), 0, 2))
    lib = library.load(root)
    assert len(lib.tracks) == len(F.TITLES) and playlists(lib) == EXPECTED
    assert not any(t.recovered for t in lib.tracks.values())
    check_repair(root, tmp_path)


def test_lost_data_page_keeps_the_rest_and_removes_dead_entries(tmp_path):
    data = F.build_pdb(F.standard_rows())
    start = F.chain(data, 0)[2] * F.SIZE                                # tracks 9 to 16
    root = F.build_drive(tmp_path / "usb", data[:start] + b"\xAA" * F.SIZE + data[start + F.SIZE:])
    lib = library.load(root)
    assert set(lib.tracks) == set(range(1, 9)) | {17, 18}
    assert len(lib.unlisted) == 8                                       # the files are still found
    wedding = next(n for n in lib.playlists if n.name == "Wedding")
    assert not wedding.tracks and [p for p, _ in wedding.gone] == [1, 2, 3]
    left = {name: [t for t in titles if F.TITLES.index(t) not in range(8, 16)]
            for name, titles in EXPECTED.items()}
    assert "1 page overwritten with garbage" in texts(check_repair(root, tmp_path, left))
    assert not any(n.gone for n in library.load(root).playlists)


def test_unreadable_and_duplicate_rows_are_switched_off(tmp_path):
    rows = F.standard_rows()
    rows[0].append(b"\xFF" * 160)
    rows[2].append(rows[2][0])
    root = F.build_drive(tmp_path / "usb", F.build_pdb(rows))
    assert "1 row that cannot be read" in texts(check_repair(root, tmp_path))


def test_destroyed_header_still_reads_but_refuses_repair(tmp_path):
    data = b"\xFF" * F.SIZE + F.build_pdb(F.standard_rows())[F.SIZE:]
    lib = library.load(F.build_drive(tmp_path, data))
    assert playlists(lib) == EXPECTED
    report = repair.examine(lib)
    assert report.damaged and not report.fixed and "header" in report.refused


@pytest.mark.parametrize("data", [b"", bytes(100), bytes(40960), b"\x5A" * 40960])
def test_no_library_left_falls_back_to_the_files(tmp_path, data):
    root = F.build_drive(tmp_path, data)
    (root / "Contents" / "tagged.mp3").write_bytes(F.id3(TIT2="Dúhový most", TPE1="Nova Kern"))
    lib = library.load(root)
    assert len(lib.tracks) == len(F.TITLES) + 1 and lib.sources == ["the audio files"]
    assert ("Dúhový most", "Nova Kern") in {(t.title, t.artist) for t in lib.tracks.values()}
    assert "Night Shift" in {t.title for t in lib.tracks.values()}      # from the file name
    assert repair.examine(lib).damaged


def test_garbage_never_crashes(tmp_path):
    rng = random.Random(1)
    root = F.build_drive(tmp_path)
    good = pdb_file(root).read_bytes()
    for _ in range(300):
        data = bytearray(good)
        for _ in range(rng.randint(1, 60)):
            data[rng.randrange(len(data))] = rng.randrange(256)
        pdb_file(root).write_bytes(data[:rng.randrange(1, len(data) + 1)] if rng.random() < .3 else data)
        lib = library.load(root)
        report = repair.examine(lib)
        export.plan(lib)
        if report.fixed:                                                # must hold what was found
            assert pdb.parse(report.fixed).structure_ok


def test_failed_write_puts_the_old_library_back(tmp_path, monkeypatch):
    broken = cut_out_page(F.build_pdb(F.standard_rows()))
    root = F.build_drive(tmp_path / "usb", broken)
    lib = library.load(root)
    fixed, write = repair.examine(lib).fixed, repair._write

    def failing(file, old, new, size):
        write(file, old, new[:-1] + b"\x01" if new == fixed else new, size)
        if new == fixed:
            raise OSError("write error")

    monkeypatch.setattr(repair, "_write", failing)
    with pytest.raises(ValueError, match="put back"):
        repair.apply(lib, fixed, tmp_path / "backups")
    assert pdb_file(root).read_bytes() == broken
    monkeypatch.undo()
    with pytest.raises(ValueError, match="no repaired library"):
        repair.apply(lib, b"", tmp_path / "backups")
    pdb_file(root).write_bytes(broken + bytes(F.SIZE))
    with pytest.raises(ValueError, match="changed since the scan"):
        repair.apply(lib, fixed, tmp_path / "backups")


def test_onelibrary_fills_in_when_export_pdb_is_gone(tmp_path):
    root = F.build_drive(tmp_path, b"")
    F.build_onelibrary(root)
    lib = library.load(root)
    assert lib.sources == ["exportLibrary.db"] and playlists(lib) == EXPECTED
    assert lib.tracks[1].bpm == 128


def test_playlist_that_only_onelibrary_knows(tmp_path):
    root = F.build_drive(tmp_path)
    F.build_onelibrary(root, {**F.PLAYLISTS, 9: ("Old set", 0, 2, False, [1, 2])})
    lib = library.load(root)
    assert playlists(lib) == {**EXPECTED, f"{library.EXTRA_FOLDER}/Old set": F.TITLES[:2]}
    assert not repair.examine(lib).fixed


# --- copying ------------------------------------------------------------------------------

def test_copy_never_overwrites_and_can_continue(tmp_path):
    rows = F.standard_rows()
    rows[0][0] = F.track(1, "Night Shift", 1, "/../outside.mp3")
    (tmp_path / "outside.mp3").write_bytes(b"not on the drive")
    root = F.build_drive(tmp_path / "usb", F.build_pdb(rows))
    lib = library.load(root)
    groups, out = export.plan(lib), tmp_path / "out"
    mine = out / "Club nights" / "Warm up" / "002 - Cold Harbour.mp3"
    mine.parent.mkdir(parents=True)
    mine.write_bytes(b"mine")

    result = export.copy(lib, groups, out)
    assert mine.read_bytes() == b"mine"
    assert (mine.parent / "002 - Cold Harbour (2).mp3").stat().st_size == 1002
    assert result.failed == [("/../outside.mp3", "the audio file is not on the drive")]
    assert (out / "Wedding" / "Wedding.m3u8").read_text(encoding="utf-8").splitlines()[1] == "001 - Salt Air.mp3"
    assert {p.name for p in (out / export.LOOSE).glob("*.mp3")} == {"Northbound.mp3", "Soft Machine.mp3"}
    assert (out / export.UNLISTED / "Night Shift.mp3").is_file()
    assert "outside.mp3" in export.write_report(lib, groups, result, out).read_text(encoding="utf-8")

    again = export.copy(lib, groups, out)
    assert not again.copied and not again.linked and again.skipped == result.copied + result.linked
    assert not list(out.rglob("*.part"))


def test_repeated_tracks_share_their_space(tmp_path):
    lib = library.load(F.build_drive(tmp_path / "usb"))
    one = export.copy(lib, export.plan(lib), tmp_path / "shared")
    two = export.copy(lib, export.plan(lib), tmp_path / "separate", share=False)
    assert (one.copied + one.linked, two.copied, two.linked) == (19, 19, 0)
    if one.linked:                      # not every file system can do this
        paths = [tmp_path / "shared" / "Club nights" / name for name in
                 ("Warm up/002 - Cold Harbour.mp3", "Closing/003 - Cold Harbour.mp3")]
        assert paths[0].samefile(paths[1])


def test_full_disk_is_reported_before_copying(tmp_path, monkeypatch):
    lib = library.load(F.build_drive(tmp_path / "usb"))
    usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(export.shutil, "disk_usage", lambda _: usage._replace(free=5000))
    with pytest.raises(OSError, match="needs 0.0 MB"):
        export.copy(lib, export.plan(lib), tmp_path / "out")
    assert not (tmp_path / "out").exists()              # no empty folder is left behind
    (tmp_path / "mine").mkdir()
    with pytest.raises(OSError, match="needs 0.0 MB"):
        export.copy(lib, export.plan(lib), tmp_path / "mine")
    assert (tmp_path / "mine").is_dir()


@pytest.mark.parametrize("full, title, artist", [
    ("Nova Kern - Paper Lanterns (Lumen Drift Extended Mix).mp3", "Paper Lanterns (Lumen Drift Extended Mix)", "Nova Kern"),
    ("[site.info] - Nova Kern - Signal Fire (Original Mix).mp3", "Nova Kern - Signal Fire (Original Mix)", "")])
def test_cut_file_names_are_completed(full, title, artist):
    def name(on_drive, title):
        return export.full_name(library.Track(1, f"/Contents/x/{on_drive}", title, artist))

    cut = full[:44] + ".mp3"                        # how rekordbox stores it on the drive
    assert name(cut, title) == full
    assert name(full[:42] + "-1.mp3", title) == full
    assert name(cut, "Something else") == cut
    assert name("Low Tide.mp3", "Low Tide (Extended Mix)") == "Low Tide.mp3"


def test_playlists_with_the_same_name_stay_apart(tmp_path):
    from pyrekordbox.rbxml import RekordboxXml
    rows = F.standard_rows()
    rows[7] += [F.node(6, "warm UP", 1, 3), F.node(7, "Warm up", 1, 4)]
    rows[8] += [F.entry(1, 17, 6), F.entry(1, 18, 7)]
    lib = library.load(F.build_drive(tmp_path, F.build_pdb(rows)))
    names = ["Warm up", "Peak time", "Closing", "warm UP (2)", "Warm up (3)"]
    assert [g.folders[-1] for g in export.plan(lib) if g.folders[0] == "Club nights"] == names
    export.write_xml(lib, tmp_path / "out.xml")
    xml = RekordboxXml(tmp_path / "out.xml")
    assert [p.name for p in xml.get_playlist("Club nights").get_playlists()] == names


def test_xml_can_be_read_by_another_program(tmp_path):
    from pyrekordbox.rbxml import RekordboxXml
    root = F.build_drive(tmp_path / "usb")
    F.build_analysis(root, 2)
    lib = library.load(root)
    file = tmp_path / "out.xml"
    warm_up = next(n.id for n in lib.playlists if n.name == "Warm up")
    assert export.write_xml(lib, file, chosen={warm_up}) == len(F.TITLES)

    xml = RekordboxXml(file)
    assert xml.num_tracks == len(F.TITLES)
    names = [xml.get_track(TrackID=k)["Name"] for k in xml.get_playlist("Club nights", "Warm up").get_tracks()]
    assert names == EXPECTED["Club nights/Warm up"]
    assert [p.name for p in xml.get_playlist("Club nights").get_playlists()] == ["Warm up"]
    track = xml.get_track(TrackID=2)
    assert track["Location"].endswith("Cold Harbour.mp3") and track["Kind"] == "MP3 File"
    assert [(t["Inizio"], t["Bpm"], t["Battito"]) for t in track.tempos] == [(0.025, 128.0, 1)]
    marks = {(m["Num"], m["Start"], m.get("End"), m["Name"]) for m in track.marks}
    assert marks == {(-1, 1.5, None, ""), (-1, 3.0, 5.0, ""), (0, 9.0, None, "Drop")}
