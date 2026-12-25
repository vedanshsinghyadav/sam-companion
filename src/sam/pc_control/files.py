"""Look at, copy, move, and tidy files in the folders the user allowed.

Nothing is ever overwritten. Nothing is deleted for good: "delete" means the Recycle Bin.
Moves, copies, and new folders are noted first, so that they can be undone.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from sam.core.logging_setup import redact_text
from sam.pc_control import windows
from sam.pc_control.errors import BlockedError, CancelledError, PCControlError
from sam.pc_control.model import Action, Check, Context, Done, Plan, Risk
from sam.pc_control.ooxml import DOCUMENT_TYPES, read_document
from sam.pc_control.policy import inside, plain_path, same

MAX_ENTRIES = 20_000
MAX_BULK = 500
MAX_TEXT = 60_000
_MAX_READ = 2_000_000
_SKIP = frozenset((".git", "node_modules", ".venv", "venv", "__pycache__", ".tox", ".mypy_cache"))
_BUSY = (".crdownload", ".part", ".partial", ".tmp", ".download")
GROUPS = {
    "Images": "jpg jpeg png gif webp bmp svg heic tif tiff ico",
    "Videos": "mp4 mkv mov avi webm wmv m4v",
    "Music": "mp3 wav flac m4a ogg aac wma opus",
    "Documents": "pdf doc docx odt rtf txt md epub",
    "Spreadsheets": "xls xlsx csv ods",
    "Presentations": "ppt pptx odp",
    "Archives": "zip rar 7z tar gz bz2 xz iso",
    "Programs": "exe msi msix appx bat cmd ps1",
    "Code": "py js ts html css json xml java c cpp h cs go rs sql ipynb sh",
}
_GROUP_OF = {ext: group for group, exts in GROUPS.items() for ext in exts.split()}


def resolve(ctx: Context, text: str, access: str = "read") -> Path:
    """Check a path. "downloads" and the like mean the user's own folder of that name."""
    known = windows.known_folder(text)
    return ctx.policy.path(str(known) if known else text, access)


def folder(ctx: Context, text: str, access: str = "read") -> Path:
    path = resolve(ctx, text, access)
    if not path.is_dir():
        raise PCControlError(f"There is no folder {path}")
    return path


def file(ctx: Context, text: str, access: str = "read") -> Path:
    path = resolve(ctx, text, access)
    if not path.is_file():
        raise PCControlError(f"There is no file {path}")
    return path


def is_link(path: Path | os.DirEntry[str]) -> bool:
    return path.is_symlink() or path.is_junction()


def stamp(path: Path) -> list[Any]:
    """What a file looks like now, so that a change is noticed."""
    info = path.stat()
    return [str(path), info.st_size, info.st_mtime_ns]


def walk(ctx: Context, top: Path) -> Iterator[Path]:
    """Yield files. Links, protected places, and files with secrets are skipped."""
    seen, waiting = 0, [top]
    while waiting:
        ctx.check_cancelled()
        try:
            entries = sorted(os.scandir(waiting.pop()), key=lambda e: e.name.lower())
        except OSError:
            continue
        for entry in entries:
            path = Path(entry.path)
            if is_link(entry) or not ctx.policy.readable(path):
                continue
            if entry.is_dir(follow_symlinks=False):
                if entry.name.lower() not in _SKIP:
                    waiting.append(path)
                continue
            seen += 1
            if seen > MAX_ENTRIES:
                raise PCControlError(f"This folder has over {MAX_ENTRIES} files. Pick a smaller.")
            yield path


def digest(path: Path, ctx: Context | None = None) -> str:
    total = hashlib.sha256()
    with path.open("rb") as source:
        while block := source.read(1 << 20):
            if ctx is not None:
                ctx.check_cancelled()
            total.update(block)
    return total.hexdigest()


def read_text(path: Path) -> str:
    """Return the text of a file or document, shortened, without passwords and keys."""
    if path.suffix.lower() in DOCUMENT_TYPES:
        return redact_text(read_document(path)[:MAX_TEXT])
    if path.stat().st_size > _MAX_READ:
        raise PCControlError("The file is too big to read (over 2 MB).")
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", "replace")
    elif b"\0" in raw[:8000]:
        raise PCControlError(f"I can't read this kind of file ({path.suffix or 'no ending'}).")
    else:
        text = raw.decode("utf-8-sig", "replace")
    return redact_text(text[:MAX_TEXT])


# Undo notes


class Journal:
    """Remembers what was moved, copied, or created, before it happens."""

    _latest = 0

    def __init__(self, ctx: Context) -> None:
        self._folder = ctx.data_dir / "undo"
        # Always later than the one before, because "last" goes by the number.
        micros = Journal._latest = max(time.time_ns() // 1000, Journal._latest + 1)
        when = time.strftime("%Y%m%d-%H%M%S", time.localtime(micros // 1_000_000))
        self.id = f"{when}-{micros % 1_000_000:06d}"
        self._steps: list[list[Any]] = []

    def note(self, kind: str, *paths: Path) -> None:
        self._steps.append([kind, *map(str, paths)])
        self._folder.mkdir(parents=True, exist_ok=True)
        draft = self._folder / f"{self.id}.tmp"
        draft.write_text(json.dumps(self._steps), encoding="utf-8")
        os.replace(draft, self._folder / f"{self.id}.json")
        for old in sorted(self._folder.glob("*.json"))[:-50]:
            old.unlink(missing_ok=True)

    @staticmethod
    def load(ctx: Context, journal_id: str) -> tuple[str, list[list[str]]]:
        folder = ctx.data_dir / "undo"
        ids = sorted(p.stem for p in folder.glob("*.json"))
        wanted = ids[-1] if journal_id == "last" and ids else journal_id
        if wanted not in ids:
            raise PCControlError("There is nothing to undo with this number.")
        steps = json.loads((folder / f"{wanted}.json").read_text(encoding="utf-8"))
        return wanted, steps

    @staticmethod
    def forget(ctx: Context, journal_id: str) -> None:
        (ctx.data_dir / "undo" / f"{journal_id}.json").unlink(missing_ok=True)


def undo_hint(journal: Journal) -> str:
    return f"You can undo this with: sam pc do files.undo id={journal.id}"


def move(source: Path, target: Path, ctx: Context) -> None:
    """Move without overwriting. To another drive: copy, compare, then remove the original."""
    try:
        os.rename(source, target)  # On Windows this fails if the target exists.
        return
    except OSError as exc:
        if getattr(exc, "winerror", 0) != 17:  # Another drive.
            raise
    if source.is_dir():
        raise PCControlError("I can move folders only within one drive. Copy it instead.")
    copy_file(source, target, ctx)
    source.unlink()


def copy_file(source: Path, target: Path, ctx: Context) -> None:
    """Copy without overwriting, and compare the result."""
    created = False
    try:
        with source.open("rb") as reader, target.open("xb") as writer:
            created = True
            while block := reader.read(1 << 20):
                ctx.check_cancelled()
                writer.write(block)
        shutil.copystat(source, target)
        if digest(source, ctx) != digest(target, ctx):
            raise PCControlError("The copy is not equal to the original.")
    except BaseException:
        if created:
            target.unlink(missing_ok=True)  # Only our own unfinished copy.
        raise


# Reading


class _FileAction(Action):
    permission = "files"


class ListFolder(_FileAction):
    id = "files.list"
    about = "show what is in a folder"
    params = {"folder": "a full path, or downloads, documents, desktop, pictures"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        path = folder(ctx, params["folder"])
        return self.plan(params, "Show a folder", str(path))

    def execute(self, ctx: Context, plan: Plan) -> Done:
        data = []
        for entry in sorted(os.scandir(plan.target), key=lambda e: (e.is_file(), e.name.lower())):
            info = entry.stat(follow_symlinks=False)
            kind = "link" if is_link(entry) else "folder" if entry.is_dir() else "file"
            data.append({"name": entry.name, "kind": kind, "bytes": info.st_size})
        folders = sum(d["kind"] == "folder" for d in data)
        files = sum(d["kind"] == "file" for d in data)
        return Done(f"{folders} folders and {files} files.", data[:1000])


class FindFiles(_FileAction):
    id = "files.find"
    about = "find files by name, such as *.pdf or invoice"
    params = {"folder": "where to look", "name": "part of the name, or a pattern with *"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "Find files by name", str(folder(ctx, params["folder"])))

    def execute(self, ctx: Context, plan: Plan) -> Done:
        wanted = plan.params["name"].strip().lower()
        pattern = wanted if any(c in wanted for c in "*?") else f"*{wanted}*"
        found = [str(p) for p in walk(ctx, Path(plan.target))
                 if fnmatch.fnmatchcase(p.name.lower(), pattern)]  # fmt: skip
        if not found:
            return Done("I found nothing with that name.", [])
        names = ", ".join(Path(p).name for p in found[:5])
        return Done(f"I found {len(found)}: {names}{' …' if len(found) > 5 else ''}", found[:500])


class ReadFile(_FileAction):
    id = "files.read"
    about = "show the text of a file or an Office document"
    params = {"path": "full path of the file"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        path = file(ctx, params["path"])
        return self.plan(params, "Read a file", str(path))

    def execute(self, ctx: Context, plan: Plan) -> Done:
        return Done(f"This is {Path(plan.target).name}.", read_text(Path(plan.target)))


def find_duplicates(ctx: Context, top: Path) -> list[dict[str, Any]]:
    """Compare sizes first, so that only likely files are read completely."""
    sizes: dict[int, list[Path]] = {}
    for path in walk(ctx, top):
        try:
            if size := path.stat().st_size:
                sizes.setdefault(size, []).append(path)
        except OSError:
            continue
    groups = []
    for size, paths in sorted(sizes.items(), reverse=True):
        same_content: dict[str, list[str]] = {}
        for path in paths if len(paths) > 1 else []:
            try:
                same_content.setdefault(digest(path, ctx), []).append(str(path))
            except OSError:
                continue
        groups += [{"bytes": size, "files": f} for f in same_content.values() if len(f) > 1]
    return groups


class Duplicates(_FileAction):
    id = "files.duplicates"
    about = "find files with exactly the same content"
    params = {"folder": "where to look"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "Find duplicate files", str(folder(ctx, params["folder"])))

    def execute(self, ctx: Context, plan: Plan) -> Done:
        groups = find_duplicates(ctx, Path(plan.target))
        wasted = sum(g["bytes"] * (len(g["files"]) - 1) for g in groups)
        if not groups:
            return Done("There are no duplicates.", [])
        return Done(
            f"{len(groups)} files exist more than once. The copies use {wasted / 1e6:.1f} MB. "
            "I did not change anything.", groups,
        )  # fmt: skip


# Changing


class NewFolder(_FileAction):
    id = "files.new_folder"
    about = "create a folder"
    params = {"path": "full path of the new folder"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        path = resolve(ctx, params["path"], "write")
        if path.exists():
            raise PCControlError(f"{path} already exists.")
        if not path.parent.is_dir():
            raise PCControlError(f"There is no folder {path.parent}")
        return self.plan(
            params, "Create a folder", str(path), Risk.LOW,
            changes=(f"new folder {path}",), undo="files.undo removes it if it is still empty",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        journal, path = Journal(ctx), Path(plan.target)
        journal.note("created", path)
        path.mkdir()
        return Done(f"I created the folder {path.name}. {undo_hint(journal)}", journal.id)

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        return Check(Path(plan.target).is_dir(), "the folder exists")


class _Transfer(_FileAction):
    """One file or folder goes from a source to a target that must not exist."""

    access = "write"
    word = ""

    def ends(self, ctx: Context, params: Mapping[str, str]) -> tuple[Path, Path]:
        source = resolve(ctx, params["source"], self.access)
        target = resolve(ctx, params["target"], "write")
        return source, target / source.name if target.is_dir() else target

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        source, target = self.ends(ctx, params)
        ctx.policy.path(str(target), "write")
        if not source.exists():
            raise PCControlError(f"There is no {source}")
        if any(same(f.path) == same(source) for f in ctx.policy.folders):
            raise BlockedError("I leave the folders themselves that you allowed in place.")
        if same(source) == same(target) and source.name == target.name:
            raise PCControlError("Source and target are the same.")
        if target.exists() and same(source) != same(target):
            raise PCControlError(f"{target} already exists. I never overwrite.")
        if not target.parent.is_dir():
            raise PCControlError(f"There is no folder {target.parent}")
        if source.is_dir() and inside(target, source) and same(source) != same(target):
            raise PCControlError("A folder cannot go into itself.")
        return self.plan(
            params, f"{self.word} a {'folder' if source.is_dir() else 'file'}", str(source),
            Risk.LOW, changes=(f"{source}  ->  {target}",), state=stamp(source),
            undo="files.undo brings back the old state",
        )  # fmt: skip


class Move(_Transfer):
    id = "files.move"
    about = "move a file or folder"
    params = {"source": "what to move", "target": "new place: a folder, or a full new path"}
    word = "Move"
    past = "moved"

    def execute(self, ctx: Context, plan: Plan) -> Done:
        source, target = self.ends(ctx, plan.params)
        journal = Journal(ctx)
        journal.note("moved", source, target)
        move(source, target, ctx)
        text = f"I {self.past} {source.name} to {target}. {undo_hint(journal)}"
        return Done(text, {"undo": journal.id, "from": str(source), "to": str(target)})

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        source, target = Path(done.data["from"]), Path(done.data["to"])
        gone = same(source) == same(target) or not source.exists()
        size = target.is_dir() or target.stat().st_size == plan.state[1]
        return Check(target.exists() and gone and size, "it is in the new place only")


class Rename(Move):
    id = "files.rename"
    about = "give a file or folder a new name"
    params = {"path": "what to rename", "name": "the new name"}
    word = "Rename"
    past = "renamed"

    def ends(self, ctx: Context, params: Mapping[str, str]) -> tuple[Path, Path]:
        source = resolve(ctx, params["path"], "write")
        name = params["name"].strip()
        if "/" in name or "\\" in name or ":" in name:
            raise BlockedError("A new name cannot contain a path.")
        return source, plain_path(str(source.parent / name))


class Copy(_Transfer):
    id = "files.copy"
    about = "copy a file or folder"
    params = {"source": "what to copy", "target": "a folder, or a full new path"}
    access = "read"
    word = "Copy"

    def execute(self, ctx: Context, plan: Plan) -> Done:
        source, target = self.ends(ctx, plan.params)
        journal, count, skipped = Journal(ctx), 0, 0
        journal.note("copied", source, target)
        if source.is_file():
            copy_file(source, target, ctx)
            count = 1
        else:
            target.mkdir()
            wanted = sum(1 for p in source.rglob("*") if p.is_file())
            for path in walk(ctx, source):
                place = target / path.relative_to(source)
                place.parent.mkdir(parents=True, exist_ok=True)
                copy_file(path, place, ctx)
                count += 1
            skipped = wanted - count
        text = f"I copied {count} file(s) to {target}. {undo_hint(journal)}"
        if skipped:
            text += f" I left out {skipped}: links, tool folders, or files with secrets."
        return Done(text, {"undo": journal.id, "to": str(target), "files": count},
                    complete=not skipped)  # fmt: skip

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        target = Path(done.data["to"])
        found = 1 if target.is_file() else sum(1 for p in target.rglob("*") if p.is_file())
        return Check(found == done.data["files"], "every copied file was compared")


class Recycle(_FileAction):
    id = "files.recycle"
    about = "put a file or folder into the Recycle Bin"
    params = {"path": "what to remove"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        path = resolve(ctx, params["path"], "write")
        if not path.exists():
            raise PCControlError(f"There is no {path}")
        if any(inside(os.path.realpath(f.path), path) for f in ctx.policy.folders):
            raise BlockedError("I don't remove the folders themselves that you allowed.")
        inner = 1
        if path.is_dir():
            inner = sum(1 for _ in path.rglob("*"))
        return self.plan(
            params, "Move to the Recycle Bin", str(path), Risk.SENSITIVE,
            changes=(f"{path} goes to the Recycle Bin"
                     + (f", with {inner} things inside" if path.is_dir() else ""),),
            state=[*stamp(path), inner], undo="restore it from the Recycle Bin on your desktop",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        windows.recycle(Path(plan.target))
        return Done(f"{Path(plan.target).name} is in the Recycle Bin.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        return Check(not Path(plan.target).exists(), "it is no longer in its old place")


def free_name(target: Path, taken: set[str]) -> Path:
    """Add a number if the name is in use, so that nothing is overwritten."""
    candidate, number = target, 2
    while same(candidate) in taken or candidate.exists():
        candidate = target.with_name(f"{target.stem} ({number}){target.suffix}")
        number += 1
    taken.add(same(candidate))
    return candidate


class Organize(_FileAction):
    id = "files.organize"
    about = "sort the loose files of a folder into Images, Documents, and so on"
    params = {"folder": "a full path, or downloads, documents, desktop, pictures"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        top = folder(ctx, params["folder"], "write")
        moves, state, taken = [], [], set[str]()
        for entry in sorted(os.scandir(top), key=lambda e: e.name.lower()):
            path = Path(entry.path)
            hidden = entry.name.startswith((".", "~$")) or entry.name.lower() == "desktop.ini"
            if (
                hidden
                or is_link(entry)
                or not entry.is_file()
                or path.suffix.lower() in _BUSY
                or not ctx.policy.readable(path)
            ):
                continue
            group = _GROUP_OF.get(path.suffix.lower().lstrip("."), "Other")
            moves.append(f"{entry.name}  ->  {free_name(top / group / entry.name, taken)
                         .relative_to(top)}")  # fmt: skip
            state.append(stamp(path))
        if not moves:
            raise PCControlError("There are no loose files to sort.")
        if len(moves) > MAX_BULK:
            raise PCControlError(f"{len(moves)} files are too many at once (limit {MAX_BULK}).")
        return self.plan(
            params, f"Sort {len(moves)} files into folders", str(top), Risk.SENSITIVE,
            changes=tuple(moves), state=state, undo="files.undo puts every file back",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        top, journal, count = Path(plan.target), Journal(ctx), 0
        reason = ""
        for change in plan.changes:
            name, _, place = change.partition("  ->  ")
            source, target = top / name, top / place
            try:
                ctx.check_cancelled()
                if is_link(target.parent):
                    raise PCControlError(f"{target.parent.name} is a link")
                if not target.parent.exists():
                    journal.note("created", target.parent)
                    target.parent.mkdir()
                journal.note("moved", source, target)
                os.rename(source, target)
            except (OSError, PCControlError) as exc:
                reason = str(exc) if isinstance(exc, PCControlError) else f"{name} did not move"
                break
            count += 1
        text = f"I sorted {count} of {len(plan.changes)} files."
        if reason:
            text += f" Then I stopped: {reason}."
        if count:
            text += f" {undo_hint(journal)}"
        if reason and not count:
            raise PCControlError(text)
        return Done(text, {"undo": journal.id, "moved": count}, complete=not reason)

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        top = Path(plan.target)
        for change, (_, size, _) in zip(plan.changes, plan.state, strict=True):
            name, _, place = change.partition("  ->  ")
            if (top / name).exists() or (top / place).stat().st_size != size:
                return Check(False, f"{name} is not where it should be.")
        return Check(True, "every file is in its new place")


class Undo(_FileAction):
    id = "files.undo"
    about = "take back a move, a copy, a new folder, or a sorting"
    params = {"id": "the number SAM told you, or last"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        journal_id, steps = Journal.load(ctx, params["id"].strip())
        changes, state = [], []
        for kind, *paths in reversed(steps):
            places = [ctx.policy.path(p, "write") for p in paths[-1:]]
            now = places[0]
            if not now.exists():
                continue
            if kind == "moved":
                old = ctx.policy.path(paths[0], "write")
                if old.exists() and same(old) != same(now):
                    raise PCControlError(f"{old} exists again, so I can't put the old one back.")
                changes.append(f"back  {now}  ->  {old}")
            elif kind == "copied":
                changes.append(f"recycle  {now}")
            elif kind == "created":
                changes.append(f"remove if empty  {now}")
            state.append(stamp(now) if kind != "created" else str(now))
        if not changes:
            raise PCControlError("There is nothing left to undo.")
        return self.plan(
            {"id": journal_id}, f"Undo {len(changes)} step(s)", journal_id, Risk.SENSITIVE,
            changes=tuple(changes), state=state, undo="do the original action again",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        count, kept = 0, 0
        for change in plan.changes:
            try:
                ctx.check_cancelled()
                kind, _, rest = change.partition("  ")
                if kind == "back":
                    now, _, old = rest.partition("  ->  ")
                    Path(old).parent.mkdir(parents=True, exist_ok=True)
                    move(Path(now), Path(old), ctx)
                elif kind == "recycle":
                    windows.recycle(Path(rest))
                elif any(Path(rest).iterdir()):
                    kept += 1
                    continue
                else:
                    Path(rest).rmdir()
            except (OSError, CancelledError):
                return Done(f"I undid {count} of {len(plan.changes)} steps, then stopped.",
                            complete=False)  # fmt: skip
            count += 1
        Journal.forget(ctx, plan.target)
        note = f" {kept} folder(s) stayed, because something is in them." if kept else ""
        return Done(f"I undid {count} step(s).{note}")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        for change in plan.changes:
            kind, _, rest = change.partition("  ")
            now, _, old = rest.partition("  ->  ")
            if kind == "back" and not Path(old).exists():
                return Check(False, f"{old} did not come back.")
            if kind == "recycle" and Path(now).exists():
                return Check(False, f"{now} is still there.")
        return Check(True, "the old state is back")


class EditText(_FileAction):
    """Replace one passage. The rest of the file, and with it the user's own work, stays."""

    id = "files.replace_text"
    about = "replace one passage in a text file, after showing the difference"
    params = {"path": "full path", "old": "the exact old text", "new": "optional: the new text"}

    def _new(self, path: Path, params: Mapping[str, str]) -> tuple[str, bytes]:
        raw = path.read_bytes()
        if len(raw) > _MAX_READ or b"\0" in raw:
            raise PCControlError("I can only change small text files.")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise PCControlError("The file is not UTF-8 text.") from None
        old, new = params["old"], params.get("new", "")
        if "\r\n" in text:
            old, new = (re.sub(r"\r?\n", "\r\n", t) for t in (old, new))
        if text.count(old) != 1:
            raise PCControlError(f"The old text appears {text.count(old)} times, not once.")
        return text, text.replace(old, new).encode("utf-8")

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        import difflib

        path = file(ctx, params["path"], "write")
        text, new = self._new(path, params)
        changed = new.decode("utf-8").splitlines()
        difference = difflib.unified_diff(text.splitlines(), changed, "now", "new", "", "", 2, "")
        return self.plan(
            params, "Change a text file", str(path), Risk.SENSITIVE,
            changes=tuple(difference), state=[*stamp(path), hashlib.sha256(new).hexdigest()],
            undo="a copy of the old file is kept in SAM's data folder",
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        path = Path(plan.target)
        _, new = self._new(path, plan.params)
        kept = save_changed(ctx, path, new)
        return Done(f"I changed {path.name}. The old version is {kept}", str(kept))

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        return Check(digest(Path(plan.target)) == plan.state[-1], "the file was read again")


def save_changed(ctx: Context, path: Path, content: bytes) -> Path:
    """Keep a copy of the old file, then replace it in one step."""
    backups = ctx.data_dir / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    kept = backups / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}-{path.name}"
    copy_file(path, kept, ctx)
    draft = path.with_name(f"{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    try:
        draft.write_bytes(content)
        os.replace(draft, path)
    finally:
        draft.unlink(missing_ok=True)
    return kept


ACTIONS = (ListFolder, FindFiles, ReadFile, Duplicates, NewFolder, Move, Rename, Copy, Recycle,
           Organize, Undo, EditText)  # fmt: skip
