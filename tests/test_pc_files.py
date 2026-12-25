"""Files and folders: nothing overwritten, nothing lost, everything can be taken back."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from pc_fakes import SECRET, Desk
from sam.pc_control import files, windows
from sam.pc_control.errors import (
    BlockedError,
    NotAllowedError,
    PCControlError,
    PlanChangedError,
)
from sam.pc_control.model import Status
from test_pc_permissions import _junction


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


@pytest.fixture
def bin_(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A folder in place of the Recycle Bin."""
    place = tmp_path / "bin"
    place.mkdir()
    monkeypatch.setattr(windows, "recycle", lambda p: os.rename(p, place / p.name))
    return place


def tree(top: Path) -> set[str]:
    return {p.relative_to(top).as_posix() for p in top.rglob("*")}


def test_list_find_and_read(desk: Desk) -> None:
    desk.file("a.txt", "Namaste दुनिया")
    desk.file("sub/invoice.pdf")
    desk.file("sub/.env", SECRET)
    desk.file("node_modules/invoice.js")
    listed = desk.do("files.list", folder=str(desk.work))
    assert [d["name"] for d in listed.data] == ["node_modules", "sub", "a.txt"]
    for name in ("invoice", "*.pdf", "INVOICE"):
        found = desk.do("files.find", folder=str(desk.work), name=name).data
        assert [Path(f).name for f in found] == ["invoice.pdf"]
    assert desk.do("files.find", folder=str(desk.work), name="env").data == []
    assert desk.do("files.read", path=str(desk.work / "a.txt")).data == "Namaste दुनिया"


def test_reading_hides_keys_and_refuses_strange_files(desk: Desk) -> None:
    text = desk.file("a.ini", "password = hunter2 and more\nname = x")
    assert "hunter2" not in desk.do("files.read", path=str(text)).data
    for name, content in (("a.bin", b"MZ\0\0"), ("big.txt", b"x" * 2_000_001)):
        result = desk.do("files.read", path=str(desk.file(name, content)))
        assert result.status is Status.FAILED
    with pytest.raises(PCControlError, match="no file"):
        desk.do("files.read", path=str(desk.work / "gone.txt"))


def test_walking_never_follows_links(desk: Desk, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text(SECRET)
    _junction(desk.work / "door", outside)
    assert desk.do("files.find", folder=str(desk.work), name="private").data == []


def test_a_known_folder_is_still_checked(desk: Desk) -> None:
    assert windows.known_folder("downloads")
    assert windows.known_folder("elsewhere") is None
    with pytest.raises(NotAllowedError):
        desk.plan("files.organize", folder="downloads")


def test_duplicates_are_only_reported(desk: Desk) -> None:
    for name in ("a.txt", "b/a.txt", "c.txt"):
        desk.file(name, "same content")
    desk.file("d.txt", "other content")  # Not the same length.
    desk.file("e.txt", "sane content")  # The same length.
    desk.file("empty1", "")
    desk.file("empty2", "")
    before = tree(desk.work)
    result = desk.do("files.duplicates", folder=str(desk.work))
    assert [len(g["files"]) for g in result.data] == [3]
    assert tree(desk.work) == before


def test_new_folder_move_rename_copy_and_undo(desk: Desk, bin_: Path) -> None:
    desk.file("a.txt", "one")
    before = tree(desk.work)
    assert desk.do("files.new_folder", path=str(desk.work / "new")).status is Status.DONE
    moved = desk.do("files.move", source=str(desk.work / "a.txt"), target=str(desk.work / "new"))
    assert moved.status is Status.DONE
    assert tree(desk.work) == {"new", "new/a.txt"}
    renamed = desk.do("files.rename", path=str(desk.work / "new" / "a.txt"), name="b.txt")
    copied = desk.do("files.copy", source=str(desk.work / "new" / "b.txt"),
                     target=str(desk.work / "c.txt"))  # fmt: skip
    assert copied.status is Status.DONE
    assert (desk.work / "c.txt").read_text() == "one"
    for result in (copied, renamed, moved):
        assert desk.do("files.undo", id=result.data["undo"]).status is Status.DONE
    assert (bin_ / "c.txt").is_file()
    assert desk.do("files.undo", id="last").status is Status.DONE  # The new folder.
    assert tree(desk.work) == before
    with pytest.raises(PCControlError, match="nothing to undo"):
        desk.plan("files.undo", id="last")


def test_nothing_is_overwritten(desk: Desk) -> None:
    a, b = desk.file("a.txt", "one"), desk.file("b.txt", "two")
    for action in ("files.move", "files.copy"):
        with pytest.raises(PCControlError, match="never overwrite"):
            desk.plan(action, source=str(a), target=str(b))
    with pytest.raises(PCControlError, match="already exists"):
        desk.plan("files.rename", path=str(a), name="b.txt")
    with pytest.raises(PCControlError, match="already exists"):
        desk.plan("files.new_folder", path=str(a))
    assert (a.read_text(), b.read_text()) == ("one", "two")


def test_a_target_that_appears_after_the_yes_is_safe(desk: Desk) -> None:
    a, target = desk.file("a.txt", "one"), desk.work / "b.txt"
    proposal = desk.plan("files.move", source=str(a), target=str(target))
    code = desk.engine.approve(proposal, channel="typed")
    target.write_text("two")
    with pytest.raises(PCControlError, match="already exists"):
        desk.engine.run(proposal, code)
    with pytest.raises(OSError):  # And even in the last moment.
        files.move(a, target, files.Context(desk.policy, desk.data))
    with pytest.raises(FileExistsError):
        files.copy_file(a, target, files.Context(desk.policy, desk.data))
    assert (a.read_text(), target.read_text()) == ("one", "two")


def test_a_changed_file_needs_a_new_yes(desk: Desk) -> None:
    a = desk.file("a.txt", "one")
    proposal = desk.plan("files.recycle", path=str(a))
    code = desk.engine.approve(proposal, channel="typed")
    a.write_text("important new text")
    with pytest.raises(PlanChangedError):
        desk.engine.run(proposal, code)
    assert a.exists()


def test_only_the_letter_case_can_change(desk: Desk) -> None:
    desk.file("a.txt")
    assert desk.do("files.rename", path=str(desk.work / "a.txt"), name="A.txt").ok
    assert [p.name for p in desk.work.iterdir()] == ["A.txt"]


@pytest.mark.parametrize("name", ["..\\a", "x/../../a", "C:\\a", "sub/a", "a:b"])
def test_a_new_name_is_no_path(desk: Desk, name: str) -> None:
    with pytest.raises(BlockedError):
        desk.plan("files.rename", path=str(desk.file("a.txt")), name=name)


def test_folders_themselves_are_kept(desk: Desk) -> None:
    with pytest.raises(BlockedError):
        desk.plan("files.recycle", path=str(desk.work))
    (desk.work / "sub").mkdir()
    with pytest.raises(BlockedError):
        desk.plan("files.move", source=str(desk.work), target=str(desk.work / "sub"))
    with pytest.raises(PCControlError, match="into itself"):
        desk.plan("files.copy", source=str(desk.work / "sub"), target=str(desk.work / "sub" / "x"))


def test_copying_a_folder_leaves_secrets_out_and_says_so(desk: Desk) -> None:
    desk.file("p/a.txt")
    desk.file("p/sub/b.txt")
    desk.file("p/.env", SECRET)
    result = desk.do("files.copy", source=str(desk.work / "p"), target=str(desk.work / "q"))
    assert result.status is Status.PARTIAL
    assert "left out 1" in result.message
    assert {"q/a.txt", "q/sub/b.txt"} <= tree(desk.work)
    assert "q/.env" not in tree(desk.work)


def test_an_interrupted_copy_leaves_no_half_file(desk: Desk) -> None:
    source = desk.file("big.bin", b"x" * 3_000_000)
    answers = iter([False, False, True])
    ctx = files.Context(desk.policy, desk.data, lambda: next(answers, True))
    with pytest.raises(files.CancelledError):
        files.copy_file(source, desk.work / "copy.bin", ctx)
    assert tree(desk.work) == {"big.bin"}


def test_recycle_is_sensitive_and_checked(desk: Desk, bin_: Path) -> None:
    a = desk.file("sub/a.txt")
    proposal = desk.plan("files.recycle", path=str(a.parent))
    assert proposal.plan.risk.label == "sensitive"
    assert "1 things inside" in proposal.plan.changes[0]
    assert desk.do("files.recycle", path=str(a.parent)).status is Status.DONE
    assert (bin_ / "sub" / "a.txt").is_file()


@pytest.mark.skipif(
    not os.environ.get("SAM_TEST_RECYCLE_BIN"), reason="leaves a file in the real Recycle Bin"
)
def test_the_real_recycle_bin(desk: Desk) -> None:
    """Windows really takes the file. It can be deleted from the Recycle Bin at any time."""
    a = desk.file("sam-test-recycle.txt", "made by a test of SAM")
    assert desk.do("files.recycle", path=str(a)).status is Status.DONE
    assert not a.exists()


def test_organize_shows_each_move_and_can_be_undone(desk: Desk) -> None:
    for name in ("a.JPG", "b.pdf", "c.xyz", "d.crdownload", ".hidden", "e.key", "Images/a.JPG"):
        desk.file(name, name)
    before = tree(desk.work)
    proposal = desk.plan("files.organize", folder=str(desk.work))
    assert proposal.plan.changes == (
        "a.JPG  ->  Images\\a (2).JPG", "b.pdf  ->  Documents\\b.pdf", "c.xyz  ->  Other\\c.xyz",
    )  # fmt: skip
    assert tree(desk.work) == before  # A plan changes nothing.
    result = desk.do("files.organize", folder=str(desk.work))
    assert result.status is Status.DONE
    assert {"Images/a (2).JPG", "Documents/b.pdf", "d.crdownload", "e.key"} <= tree(desk.work)
    with pytest.raises(PCControlError, match="no loose files"):  # Again is not twice.
        desk.plan("files.organize", folder=str(desk.work))
    assert desk.do("files.undo", id="last").status is Status.DONE
    assert tree(desk.work) == before


def test_organize_stops_at_the_first_problem_and_says_what_is_done(desk: Desk) -> None:
    for name in ("a.txt", "b.txt", "c.txt"):
        desk.file(name)
    with (desk.work / "b.txt").open():  # In use, so Windows does not move it.
        result = desk.do("files.organize", folder=str(desk.work))
    assert result.status is Status.PARTIAL
    assert "1 of 3" in result.message
    assert tree(desk.work) == {"Documents", "Documents/a.txt", "b.txt", "c.txt"}
    assert desk.do("files.undo", id="last").ok
    assert tree(desk.work) == {"a.txt", "b.txt", "c.txt"}


def test_organize_can_be_stopped(desk: Desk) -> None:
    for number in range(5):
        desk.file(f"{number}.txt")
    proposal = desk.plan("files.organize", folder=str(desk.work))
    code = desk.engine.approve(proposal, channel="typed")
    calls = iter([False] * 3)
    result = desk.engine.run(proposal, code, is_cancelled=lambda: next(calls, True))
    assert result.status is Status.PARTIAL
    assert "as you asked" in result.message
    assert desk.do("files.undo", id="last").ok
    assert tree(desk.work) == {f"{n}.txt" for n in range(5)}


def test_too_many_files_at_once(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(files, "MAX_BULK", 1)
    monkeypatch.setattr(files, "MAX_ENTRIES", 1)
    desk.file("a.txt")
    desk.file("b.txt")
    with pytest.raises(PCControlError, match="too many"):
        desk.plan("files.organize", folder=str(desk.work))
    assert desk.do("files.find", folder=str(desk.work), name="a").status is Status.FAILED


def test_undo_never_overwrites_or_leaves_the_allowed_folders(desk: Desk) -> None:
    a = desk.file("a.txt", "one")
    desk.do("files.move", source=str(a), target=str(desk.work / "b.txt"))
    a.write_text("new")
    with pytest.raises(PCControlError, match="exists again"):
        desk.plan("files.undo", id="last")
    a.unlink()
    desk.allow(folders=())
    with pytest.raises(NotAllowedError):
        desk.plan("files.undo", id="last")
    with pytest.raises(PCControlError):
        desk.plan("files.undo", id="..\\..\\x")


def test_replace_text_shows_the_difference_and_keeps_the_old_file(desk: Desk) -> None:
    a = desk.file("a.py", "x = 1\r\ny = 2\r\nz = 3\r\n")
    proposal = desk.plan("files.replace_text", path=str(a), old="y = 2", new="y = 5\ny2 = 6")
    assert {"-y = 2", "+y = 5", "+y2 = 6"} <= set(proposal.plan.changes)
    result = desk.do("files.replace_text", path=str(a), old="y = 2", new="y = 5\ny2 = 6")
    assert result.status is Status.DONE
    assert a.read_bytes() == b"x = 1\r\ny = 5\r\ny2 = 6\r\nz = 3\r\n"
    assert Path(result.data).read_bytes() == b"x = 1\r\ny = 2\r\nz = 3\r\n"
    for old in ("=", "nothing"):
        with pytest.raises(PCControlError, match="not once"):
            desk.plan("files.replace_text", path=str(a), old=old, new="")
    assert [p.name for p in desk.work.iterdir()] == ["a.py"]


def test_the_log_holds_no_content(desk: Desk) -> None:
    a = desk.file("a.txt", SECRET)
    desk.do("files.read", path=str(a))
    desk.do("files.replace_text", path=str(a), old=SECRET, new=SECRET + "2")
    assert SECRET not in desk.log
