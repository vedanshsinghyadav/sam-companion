"""Documents without Office: written, read again, extended, and exported."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from pc_fakes import Desk
from sam.pc_control import documents, windows
from sam.pc_control.browser_link import find_edge
from sam.pc_control.errors import BlockedError, PCControlError
from sam.pc_control.model import Risk, Status

TEXT = "# Plan & <Ziel>\nHello दुनिया.\n\n# Two\n- first\n- second"
TABLE = "Name | Marks\nAsha | 91\nRavi | 85.5\n=1+1 | 007"


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


@pytest.mark.parametrize("kind", ["docx", "pptx", "xlsx", "md", "txt", "csv"])
def test_create_read_and_undo(desk: Desk, kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    path = desk.work / f"new.{kind}"
    text = TABLE if kind in ("xlsx", "csv") else TEXT
    result = desk.do("documents.create", path=str(path), text=text)
    assert result.status is Status.DONE, result.message
    read = desk.do("files.read", path=str(path)).data
    for word in ("Asha", "85.5") if text == TABLE else ("Plan & <Ziel>", "दुनिया", "second"):
        assert word in read
    with pytest.raises(PCControlError, match="never overwrite"):
        desk.plan("documents.create", path=str(path), text="other")
    monkeypatch.setattr(windows, "recycle", lambda p: p.unlink())
    assert desk.do("files.undo", id="last").status is Status.DONE
    assert not path.exists()


def test_office_files_are_complete_packages(desk: Desk) -> None:
    from xml.etree import ElementTree

    for kind in ("docx", "xlsx", "pptx"):
        path = desk.work / f"a.{kind}"
        assert desk.do("documents.create", path=str(path), text=TEXT).ok
        with zipfile.ZipFile(path) as package:
            assert package.testzip() is None
            assert "[Content_Types].xml" in package.namelist()
            for name in package.namelist():
                assert not name.endswith(("vbaProject.bin", ".exe"))
                ElementTree.fromstring(package.read(name))  # noqa: S314


def test_a_sheet_never_holds_a_formula_from_text(desk: Desk) -> None:
    """Text such as =1+1 stays text, so a document cannot start anything in Excel."""
    path = desk.work / "a.xlsx"
    assert desk.do("documents.create", path=str(path), text=TABLE).ok
    with zipfile.ZipFile(path) as package:
        sheet = package.read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in sheet
    assert "=1+1" in desk.do("files.read", path=str(path)).data
    assert "007" in desk.do("files.read", path=str(path)).data


@pytest.mark.parametrize("kind", ["docx", "pptx", "xlsx", "md", "csv"])
def test_add_keeps_the_old_version(desk: Desk, kind: str) -> None:
    path = desk.work / f"a.{kind}"
    assert desk.do("documents.create", path=str(path), text="old | 1").ok
    before = path.read_bytes()
    assert desk.plan("documents.add", path=str(path), text="new | 2").plan.risk is Risk.SENSITIVE
    result = desk.do("documents.add", path=str(path), text="new | 2")
    assert result.status is Status.DONE, result.message
    read = desk.do("files.read", path=str(path)).data
    assert read.index("old") < read.index("new")
    assert Path(result.data["old"]).read_bytes() == before


def test_add_refuses_what_it_cannot_do_safely(desk: Desk) -> None:
    path = desk.work / "a.docx"
    assert desk.do("documents.create", path=str(path), text="x").ok
    desk.file("~$a.docx")
    with pytest.raises(PCControlError, match="open in Office"):
        desk.plan("documents.add", path=str(path), text="y")
    odd = desk.file("odd.txt", "häl".encode("utf-16"))
    with pytest.raises(PCControlError, match="UTF-8"):
        desk.plan("documents.add", path=str(odd), text="y")
    with pytest.raises(PCControlError, match="I can add"):
        desk.plan("documents.add", path=str(desk.file("a.pdf")), text="y")


def test_broken_and_hostile_documents(desk: Desk) -> None:
    broken = desk.file("broken.docx", b"PK\x03\x04 not a document")
    assert desk.do("files.read", path=str(broken)).status is Status.FAILED
    entity = desk.work / "entity.docx"
    with zipfile.ZipFile(entity, "w") as package:
        package.writestr("[Content_Types].xml", "<Types/>")
        package.writestr(
            "word/document.xml",
            '<!DOCTYPE d [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><d>&b;</d>',
        )
    assert desk.do("files.read", path=str(entity)).status is Status.FAILED
    huge = desk.work / "huge.docx"
    with zipfile.ZipFile(huge, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("word/document.xml", b" " * 120_000_000)
    assert desk.do("files.read", path=str(huge)).status is Status.FAILED


def test_strange_kinds_and_places(desk: Desk) -> None:
    for name in ("a.docm", "a.exe", "a"):
        with pytest.raises(PCControlError, match="I can write"):
            desk.plan("documents.create", path=str(desk.work / name), text="x")
    with pytest.raises(PCControlError, match="no folder"):
        desk.plan("documents.create", path=str(desk.work / "x" / "a.txt"), text="x")
    with pytest.raises(BlockedError):
        desk.plan("documents.create", path=str(desk.work / ".." / "a.txt"), text="x")


def test_a_report_only_uses_the_documents(desk: Desk) -> None:
    desk.file("a.md", "# Trip\nWe go to Pune. It is warm. Third sentence.")
    desk.file("b.docx", b"broken")
    path = desk.work / "report.md"
    result = desk.do("documents.report", folder=str(desk.work), path=str(path))
    assert result.status is Status.DONE
    assert "could not read 1" in result.message
    text = path.read_text(encoding="utf-8")
    assert "We go to Pune." in text
    assert "Third sentence" not in text
    assert "Not read:" in text
    with pytest.raises(PCControlError, match="no documents"):
        (desk.work / "empty").mkdir()
        desk.plan("documents.report", folder=str(desk.work / "empty"), path=str(desk.work / "r.md"))


@pytest.mark.skipif(find_edge() is None, reason="needs Microsoft Edge")
def test_export_as_pdf(desk: Desk) -> None:
    source = desk.file("a.md", "Hello <script>x</script> दुनिया")
    target = desk.work / "a.pdf"
    result = desk.do("documents.pdf", path=str(source), target=str(target))
    assert result.status is Status.DONE, result.message
    assert target.read_bytes().startswith(b"%PDF-")
    assert list((desk.data / "tmp").iterdir()) == []


def test_without_edge_there_is_no_pdf(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(documents, "find_edge", lambda: None)
    assert desk.do("documents.abilities").data["export"] == []
    with pytest.raises(PCControlError, match="need Microsoft Edge"):
        desk.plan("documents.pdf", path=str(desk.file("a.md")), target=str(desk.work / "a.pdf"))
