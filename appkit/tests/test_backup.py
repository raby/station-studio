import datetime as dt
import json
import os
import zipfile

import pytest

from station_appkit import backup as kit

NOW = dt.datetime(2026, 12, 4, 9, 30)


def _ok(name):
    return name in ("config.json", "notes.txt") or name.startswith("logos/")


def test_a_backup_is_its_files_and_what_made_it(tmp_path):
    out = tmp_path / "b.zip"
    kit.pack(out, app="Station Player", version="0.31.0", now=NOW,
             files={"config.json": b'{"a": 1}', "logos/abc.png": b"PNG"}, about={"stations": 3})
    with zipfile.ZipFile(out) as zf:
        assert sorted(zf.namelist()) == ["backup.json", "config.json", "logos/abc.png"]
        assert json.loads(zf.read("backup.json")) == {
            "format": 1, "app": "Station Player", "version": "0.31.0", "created": "2026-12-04T09:30:00",
            "about": {"stations": 3}}
    contents = kit.unpack(out, app="Station Player", allowed=_ok)
    assert contents.files == {"config.json": b'{"a": 1}', "logos/abc.png": b"PNG"}
    assert contents.about == {"stations": 3} and contents.json("config.json") == {"a": 1}
    assert not list(tmp_path.glob("*.part"))
    assert kit.to_bytes(app="Station Player", version="1", files={}, now=NOW)[:2] == b"PK"


def test_a_download_is_named_for_the_app_and_when():
    assert kit.file_name("Station Server", NOW) == "Station Server backup 2026-12-04 0930.zip"


def test_a_folders_files(tmp_path):
    (tmp_path / "logos").mkdir()
    (tmp_path / "logos" / "a.png").write_bytes(b"a")
    (tmp_path / "logos" / "skip.tmp").write_bytes(b"x")
    (tmp_path / "logos" / "sub").mkdir()
    assert kit.folder_files(tmp_path / "logos", "logos", lambda p: p.suffix == ".png") == {"logos/a.png": b"a"}
    assert kit.folder_files(tmp_path / "none", "logos") == {}


def _zip(path, members):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def _manifest(**kw):
    return json.dumps({"format": 1, "app": "Station Player", "version": "0.31.0", **kw}).encode()


@pytest.mark.parametrize("members, words", [
    ({"photo.jpg": b"x"}, "That .zip isn't a Station Player backup"),
    ({"station-studio-backup.json": b"{}", "station_studio.db": b""}, "That's a Station Studio backup: restore it in Station Studio."),
    ({"backup.json": b"{"}, "description can't be read"),
    ({"backup.json": b"[]"}, "That .zip isn't a Station Player backup"),
    ({"backup.json": _manifest(app="Station Server")}, "That's a Station Server backup: restore it in Station Server."),
    ({"backup.json": _manifest(app="Something")}, "That .zip isn't a Station Player backup"),
    ({"backup.json": _manifest(format=2, version="9.0")}, r"made by a newer Station Player \(9.0\): update"),
    ({"backup.json": _manifest(), "../../evil.sh": b"x"}, "has a file it shouldn't: ../../evil.sh"),
    ({"backup.json": _manifest(), "/etc/passwd": b"x"}, "has a file it shouldn't"),
    ({"backup.json": _manifest(), "logos\\..\\x": b"x"}, "has a file it shouldn't"),
    ({"backup.json": _manifest(), "cookies.sqlite": b"x"}, "has a file it shouldn't: cookies.sqlite"),
])
def test_what_isnt_a_backup_says_so(tmp_path, members, words):
    with pytest.raises(kit.BackupError, match=words):
        kit.unpack(_zip(tmp_path / "u.zip", members), app="Station Player", allowed=_ok)


def test_not_a_zip_at_all(tmp_path):
    (tmp_path / "u").write_text("hello")
    with pytest.raises(kit.BackupError, match="That isn't a Station Player backup: choose the .zip"):
        kit.unpack(tmp_path / "u", app="Station Player", allowed=_ok)


def test_too_big_isnt_a_backup(tmp_path):
    _zip(tmp_path / "u.zip", {"backup.json": _manifest(), "notes.txt": b"x" * 2000})
    with pytest.raises(kit.BackupError, match="too big"):
        kit.unpack(tmp_path / "u.zip", app="Station Player", allowed=_ok, max_bytes=1000)


def test_a_damaged_backup_says_so(tmp_path):
    kit.pack(tmp_path / "b.zip", app="Station Player", version="1", files={"notes.txt": os.urandom(5000)})
    data = bytearray((tmp_path / "b.zip").read_bytes())
    data[300:340] = b"\x00" * 40
    (tmp_path / "bad.zip").write_bytes(bytes(data))
    with pytest.raises(kit.BackupError, match="damaged"):
        kit.unpack(tmp_path / "bad.zip", app="Station Player", allowed=_ok)


def test_a_file_that_isnt_json(tmp_path):
    contents = kit.Contents(manifest={}, files={"config.json": b"nope"})
    with pytest.raises(kit.BackupError, match="config.json can't be read"):
        contents.json("config.json")
    with pytest.raises(kit.BackupError, match="missing.json can't be read"):
        contents.json("missing.json")


def test_packing_refuses_a_name_that_would_go_elsewhere(tmp_path):
    with pytest.raises(kit.BackupError, match="shouldn't"):
        kit.pack(tmp_path / "b.zip", app="Station Player", version="1", files={"../x": b""})


def test_what_was_there_is_kept_first_the_last_few(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    written = []

    def write(path):
        written.append(path.name)
        path.write_bytes(b"PK")

    for minute in range(5):
        kit.save_before(folder, write, NOW.replace(minute=minute))
    same_second = kit.save_before(folder, write, NOW.replace(minute=4))
    assert same_second.name == "before-restore-20261204-090400-2.zip"
    assert sorted(p.name for p in folder.iterdir()) == [
        "before-restore-20261204-090300.zip", "before-restore-20261204-090400-2.zip",
        "before-restore-20261204-090400.zip"]


def test_nothing_restored_when_what_was_there_cant_be_kept(tmp_path):
    def full(path):
        raise OSError(28, "No space left on device")

    with pytest.raises(kit.BackupError, match="Couldn't save what's here first, so nothing was restored. "
                                             ".*No space left"):
        kit.save_before(tmp_path, full, NOW)


def test_writing_a_file_whole(tmp_path):
    kit.write_file(tmp_path / "deep" / "config.json", b"{}")
    assert (tmp_path / "deep" / "config.json").read_bytes() == b"{}"
    assert [p.name for p in (tmp_path / "deep").iterdir()] == ["config.json"]


def test_one_backup_waits_and_one_restores_at_a_time():
    waiting = kit.Waiting()
    first = waiting.put(kit.Contents(manifest={"n": 1}))
    second = waiting.put(kit.Contents(manifest={"n": 2}))
    with pytest.raises(kit.BackupError, match="isn't waiting to be restored any more"):
        waiting.take(first)  # the second took its place
    assert waiting.take(second).manifest == {"n": 2}
    for attempt in (lambda: waiting.put(kit.Contents({})), lambda: waiting.forget(second),
                    lambda: waiting.take(second)):
        with pytest.raises(kit.BackupError, match="being restored"):
            attempt()
    waiting.release(restored=False)  # it didn't: still there to try again
    assert waiting.take(second).manifest == {"n": 2}
    waiting.release(restored=True)
    with pytest.raises(kit.BackupError, match="isn't waiting"):
        waiting.take(second)
    third = waiting.put(kit.Contents({}))
    waiting.forget("someone else's")
    waiting.forget(third)
    with pytest.raises(kit.BackupError, match="isn't waiting"):
        waiting.take(third)


def test_a_huge_description_isnt_one(tmp_path, monkeypatch):
    monkeypatch.setattr(kit, "MANIFEST_MAX", 100)
    _zip(tmp_path / "u.zip", {"backup.json": _manifest(padding="x" * 200)})
    with pytest.raises(kit.BackupError, match="That .zip isn't a Station Player backup"):
        kit.unpack(tmp_path / "u.zip", app="Station Player", allowed=_ok)


def test_not_tidying_the_old_ones_doesnt_stop_a_restore(tmp_path, monkeypatch):
    """What's here is saved: the tidying after failing is no reason not
    to restore."""
    folder = tmp_path / "backups"
    folder.mkdir()
    real = type(folder).iterdir

    def unreadable(self):
        if self == folder:
            raise PermissionError(13, "Permission denied")
        return real(self)

    monkeypatch.setattr(type(folder), "iterdir", unreadable)
    saved = kit.save_before(folder, lambda path: path.write_bytes(b"PK"), NOW)
    assert saved.read_bytes() == b"PK"
