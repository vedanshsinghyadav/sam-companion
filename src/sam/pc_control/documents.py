"""Create, extend, summarize, and export documents, on this computer and without Office."""

from __future__ import annotations

import hashlib
import html
import os
import re
import shutil
import time
import uuid
from collections.abc import Mapping
from pathlib import Path

from sam.pc_control.browser_link import find_edge
from sam.pc_control.errors import PCControlError
from sam.pc_control.files import (
    Journal,
    copy_file,
    digest,
    file,
    folder,
    read_text,
    resolve,
    save_changed,
    stamp,
    undo_hint,
    walk,
)
from sam.pc_control.model import Action, Check, Context, Done, Plan, Risk
from sam.pc_control.ooxml import NEW, add_to
from sam.pc_control.process import find_program, run_program

PLAIN = (".txt", ".md", ".csv")
_MAX_NEW = 500_000
_READABLE = (*NEW, *PLAIN, ".log", ".json", ".html")


def _content(kind: str, text: str) -> bytes:
    if kind in NEW:
        return NEW[kind](text)
    if kind in PLAIN:
        # Excel needs the mark at the beginning to read Hindi in a CSV file.
        return (text.rstrip() + "\n").encode("utf-8-sig" if kind == ".csv" else "utf-8")
    raise PCControlError(f"I can write {', '.join((*NEW, *PLAIN))} files.")


class _DocumentAction(Action):
    permission = "documents"

    def new_path(self, ctx: Context, text: str) -> Path:
        path = resolve(ctx, text, "write")
        if path.exists():
            raise PCControlError(f"{path} already exists. I never overwrite.")
        if not path.parent.is_dir():
            raise PCControlError(f"There is no folder {path.parent}")
        return path

    def write_new(self, ctx: Context, path: Path, content: bytes) -> Journal:
        journal = Journal(ctx)
        journal.note("copied", path)
        with path.open("xb") as target:
            target.write(content)
        return journal


class Abilities(_DocumentAction):
    id = "documents.abilities"
    about = "what SAM can do with documents on this computer"

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "Look for document programs", "this computer")

    def execute(self, ctx: Context, plan: Plan) -> Done:
        import winreg

        found = []
        for name, exe in (("Word", "winword"), ("Excel", "excel"), ("PowerPoint", "powerpnt")):
            try:
                key = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}.exe"
                if os.path.isfile(winreg.QueryValue(winreg.HKEY_LOCAL_MACHINE, key).strip('"')):
                    found.append(name)
            except OSError:
                continue
        data = {
            "read": list(_READABLE),
            "write": [*NEW, *PLAIN],
            "export": [".pdf"] if find_edge() else [],
            "installed": found + (["LibreOffice"] if find_program("soffice") else []),
        }
        programs = ", ".join(data["installed"]) or "no Office program"
        return Done(f"I need no Office program for documents. Installed: {programs}.", data)


class CreateDocument(_DocumentAction):
    id = "documents.create"
    about = "create a .docx, .xlsx, .pptx, .md, .txt, or .csv file"
    params = {
        "path": "full path of the new file",
        "text": "its text. Tables: cells divided by |. Slides: divided by an empty line",
    }

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        path = self.new_path(ctx, params["path"])
        if len(params["text"]) > _MAX_NEW:
            raise PCControlError("The text is too long.")
        _content(path.suffix.lower(), params["text"])
        return self.plan(
            params, f"Create a {path.suffix} document", str(path), Risk.LOW,
            changes=(f"new file {path} with {len(params['text'].split())} words",),
            undo="files.undo puts it into the Recycle Bin",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        path = Path(plan.target)
        content = _content(path.suffix.lower(), plan.params["text"])
        journal = self.write_new(ctx, path, content)
        data = {"undo": journal.id, "sha256": hashlib.sha256(content).hexdigest()}
        return Done(f"I created {path.name}. {undo_hint(journal)}", data)

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        path = Path(plan.target)
        good = digest(path) == done.data["sha256"]
        read_text(path)  # Raises if SAM cannot open its own document.
        return Check(good, "the file was opened and read again")


class AddToDocument(_DocumentAction):
    id = "documents.add"
    about = "add text, rows, or slides at the end of an existing document"
    params = {"path": "full path of the document", "text": "what to add"}

    def _new(self, path: Path, text: str) -> bytes:
        kind = path.suffix.lower()
        if kind in NEW:
            return add_to(path, text)
        if kind in PLAIN:
            old = path.read_bytes()
            try:
                old.decode("utf-8")
            except ValueError:
                raise PCControlError(f"{path.name} is not saved as UTF-8 text.") from None
            between = b"" if not old or old.endswith(b"\n") else b"\n"
            return old + between + (text.rstrip() + "\n").encode("utf-8")
        raise PCControlError(f"I can add to {', '.join((*NEW, *PLAIN))} files.")

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        path = file(ctx, params["path"], "write")
        if path.with_name(f"~${path.name}").exists() or path.with_name(
            f"~${path.name[2:]}"
        ).exists():
            raise PCControlError(f"{path.name} is open in Office. Please close it first.")
        self._new(path, params["text"])
        return self.plan(
            params, "Add to a document", str(path), Risk.SENSITIVE,
            changes=tuple(f"+ {line}" for line in params["text"].splitlines()[:200]),
            state=stamp(path), undo="a copy of the old file is kept in SAM's data folder",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        path = Path(plan.target)
        content = self._new(path, plan.params["text"])
        kept = save_changed(ctx, path, content)
        return Done(f"I added it to {path.name}. The old version is {kept}",
                    {"old": str(kept), "sha256": hashlib.sha256(content).hexdigest()})  # fmt: skip

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        path = Path(plan.target)
        good = digest(path) == done.data["sha256"]
        read_text(path)
        return Check(good, "the document was opened and read again")


def summary_of(text: str, sentences: int = 2) -> str:
    """The first sentences of a text. No model is involved, so nothing is made up."""
    plain = " ".join(re.sub(r"^\[(?:Slide|Sheet) \d+\]", "", text, flags=re.M).split())
    return " ".join(re.split(r"(?<=[.!?।])\s+", plain)[:sentences])[:400]


class DocumentReport(_DocumentAction):
    id = "documents.report"
    about = "write a report about the documents in a folder: size, words, and beginning"
    params = {"folder": "folder with the documents", "path": "full path of the new report"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        top, path = folder(ctx, params["folder"]), self.new_path(ctx, params["path"])
        if path.suffix.lower() not in (*NEW, *PLAIN):
            raise PCControlError(f"I can write {', '.join((*NEW, *PLAIN))} files.")
        found = [p for p in walk(ctx, top) if p.suffix.lower() in _READABLE][:200]
        if not found:
            raise PCControlError("There are no documents that I can read.")
        return self.plan(
            params, f"Write a report about {len(found)} documents", str(path), Risk.LOW,
            changes=(f"new file {path}", *(f"reads {p}" for p in found)),
            state=[stamp(p) for p in found], undo="files.undo puts it into the Recycle Bin",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        path, unread = Path(plan.target), 0
        lines = [f"# Report about {len(plan.state)} documents", time.strftime("%d.%m.%Y %H:%M")]
        for name, size, _ in plan.state:
            ctx.check_cancelled()
            lines += ["", f"## {Path(name).name}"]
            try:
                text = read_text(Path(name))
                lines += [f"{len(text.split())} words, {size / 1000:.1f} kB", summary_of(text)]
            except PCControlError as exc:
                unread += 1
                lines.append(f"Not read: {exc}")
        content = _content(path.suffix.lower(), "\n".join(lines))
        journal = self.write_new(ctx, path, content)
        note = f" I could not read {unread} of them." if unread else ""
        data = {"undo": journal.id, "sha256": hashlib.sha256(content).hexdigest()}
        return Done(f"The report is {path}.{note} {undo_hint(journal)}", data)

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        good = digest(Path(plan.target)) == done.data["sha256"]
        return Check(good, "the report was read again")


class ExportPdf(_DocumentAction):
    id = "documents.pdf"
    about = "save the text of a document as PDF"
    params = {"path": "full path of the document", "target": "full path of the new .pdf"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        path, target = file(ctx, params["path"]), self.new_path(ctx, params["target"])
        if target.suffix.lower() != ".pdf":
            raise PCControlError("The new file must end with .pdf")
        if path.suffix.lower() not in _READABLE:
            raise PCControlError(f"I can't read {path.suffix} documents.")
        if find_edge() is None:
            raise PCControlError("I need Microsoft Edge to make a PDF, and did not find it.")
        return self.plan(
            params, "Save as PDF", str(target), Risk.LOW, changes=(f"new file {target}",),
            state=stamp(path), undo="files.undo puts it into the Recycle Bin",
            warnings=("The PDF holds the text only, without pictures and design.",),
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        source, target, edge = Path(plan.state[0]), Path(plan.target), find_edge()
        if edge is None:
            raise PCControlError("Microsoft Edge is gone.")
        work = ctx.data_dir / "tmp" / uuid.uuid4().hex
        work.mkdir(parents=True)
        try:
            page = work / "page.html"
            page.write_text(
                "<!DOCTYPE html><meta charset=utf-8><meta http-equiv=Content-Security-Policy "
                "content=\"default-src 'none'; style-src 'unsafe-inline'\"><style>body{font:11pt "
                "'Segoe UI','Nirmala UI';white-space:pre-wrap}</style>"
                + html.escape(read_text(source)),
                encoding="utf-8",
            )
            made = work / "out.pdf"
            run_program(ctx, [
                str(edge), "--headless", "--disable-gpu", "--no-first-run", "--disable-sync",
                "--disable-extensions", "--disable-background-networking",
                "--host-resolver-rules=MAP * ~NOTFOUND", f"--user-data-dir={work / 'profile'}",
                "--no-pdf-header-footer", f"--print-to-pdf={made}", page.as_uri(),
            ], work, 60)  # fmt: skip
            if not made.is_file():
                raise PCControlError("Edge did not make a PDF.")
            journal = Journal(ctx)
            journal.note("copied", target)
            copy_file(made, target, ctx)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return Done(f"I saved {target.name}. {undo_hint(journal)}", journal.id)

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        data = Path(plan.target).read_bytes()
        good = data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]
        return Check(good, "it is a complete PDF file")


ACTIONS = (Abilities, CreateDocument, AddToDocument, DocumentReport, ExportPdf)
