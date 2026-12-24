"""Download the optional AI model and its runner after you approve the list.

    python tools/get_chat_model.py runtime-cuda gemma-4-e4b

SAM never runs this itself. Files are pinned to fixed versions and checked by SHA-256. No
account is needed and nothing about you is sent.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from get_voice_models import _hash, fetch

MANIFEST = Path(__file__).with_name("chat_models.json")
RECEIPT = "installed.json"  # Lists the archives that were unpacked into a folder.
MAX_UNPACKED_BYTES = 4 * 10**9


def _receipt(folder: Path) -> list[str]:
    try:
        return list(json.loads((folder / RECEIPT).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def ready(item: dict[str, Any], dest: Path) -> bool:
    if "unpack_to" in item:
        return item["sha256"] in _receipt(dest / item["unpack_to"])
    path = dest / item["file"]
    right_size = path.is_file() and path.stat().st_size == int(item["bytes"])
    return right_size and _hash(path) == item["sha256"]


def unpack(archive: Path, folder: Path, checksum: str) -> None:
    """Unpack a verified archive. Refuses names that would leave `folder`."""
    with zipfile.ZipFile(archive) as packed:
        members = [m for m in packed.infolist() if not m.is_dir()]
        for member in members:
            path = PurePosixPath(member.filename)
            if path.is_absolute() or ".." in path.parts or set(member.filename) & set("\\:"):
                raise SystemExit("The archive contains an unsafe file name; nothing was unpacked.")
        if sum(m.file_size for m in members) > MAX_UNPACKED_BYTES:
            raise SystemExit("The archive is larger than expected; nothing was unpacked.")
        folder.mkdir(parents=True, exist_ok=True)
        packed.extractall(folder, members)
    receipt = json.dumps([*_receipt(folder), checksum], indent=1)
    (folder / RECEIPT).write_text(receipt, encoding="utf-8")


def main() -> int:
    items = json.loads(MANIFEST.read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sets", nargs="+", choices=sorted({item["set"] for item in items}))
    parser.add_argument("--dest", type=Path, default=Path("data/models/chat"))
    args = parser.parse_args()
    if {"runtime-cuda", "runtime-vulkan"} <= set(args.sets):
        parser.error("choose one runtime")

    wanted = []
    for item in items:
        if item["set"] in args.sets:
            if ready(item, args.dest):
                print(f"ready     {item['file']}")
            else:
                wanted.append(item)
                print(f"download  {item['file']}  {int(item['bytes']) / 1e6:.0f} MB")
                print(f"          {item['url']}")
    if not wanted:
        print("Everything is already here.")
        return 0
    total = sum(int(item["bytes"]) for item in wanted)
    existing = next(p for p in [args.dest.resolve(), *args.dest.resolve().parents] if p.exists())
    if shutil.disk_usage(existing).free < total * 2:
        raise SystemExit("There is not enough free disk space.")
    if input(f"Download {total / 1e6:.0f} MB to {args.dest}? Type yes: ").strip().lower() != "yes":
        print("Nothing was downloaded.")
        return 1
    for item in wanted:
        path = args.dest / item["file"]
        fetch(item, path)
        if "unpack_to" in item:
            try:
                unpack(path, args.dest / item["unpack_to"], item["sha256"])
            finally:
                path.unlink()
        print(f"verified  {item['file']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
