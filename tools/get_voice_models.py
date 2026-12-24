"""Download optional voice models after you approve the list. SAM never runs this itself.

    python tools/get_voice_models.py whisper-small kokoro

Files are pinned to fixed revisions and checked by SHA-256. No account is needed and
nothing about you is sent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
import urllib.request
from pathlib import Path
from typing import Any

MANIFEST = Path(__file__).with_name("voice_models.json")
CHUNK = 1024 * 1024


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def fetch(item: dict[str, Any], target: Path) -> None:
    """Download to a `.part` file and rename it only if size and checksum match."""
    if not item["url"].startswith("https://"):
        raise SystemExit(f"Refusing a non-HTTPS address for {item['file']}.")
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    limit, received = int(item["bytes"]), 0
    try:
        with (
            urllib.request.urlopen(item["url"], timeout=60) as source,  # noqa: S310
            part.open("wb") as out,
        ):
            while block := source.read(CHUNK):
                received += len(block)
                if received > limit:
                    raise SystemExit(f"{item['file']} is larger than expected; stopped.")
                out.write(block)
        if _hash(part) != item["sha256"]:
            raise SystemExit(f"{item['file']} failed its checksum and was deleted.")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def ready(item: dict[str, Any], dest: Path) -> bool:
    """Check the finished files; an archive itself is not kept."""
    files = item.get("unpack") or [item]
    return all(
        (dest / f["file"]).is_file() and _hash(dest / f["file"]) == f["sha256"] for f in files
    )


def unpack(item: dict[str, Any], archive: Path, dest: Path) -> None:
    """Copy only the listed files out of `archive`, to the paths in the manifest."""
    with tarfile.open(archive) as tar:
        for wanted in item["unpack"]:
            source = tar.extractfile(wanted["member"])
            data = source.read() if source else b""
            if hashlib.sha256(data).hexdigest() != wanted["sha256"]:
                raise SystemExit(f"{wanted['file']} failed its checksum.")
            target = dest / wanted["file"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)


def main() -> int:
    items = json.loads(MANIFEST.read_text(encoding="utf-8"))
    names = sorted({item["set"] for item in items})
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sets", nargs="+", choices=names)
    parser.add_argument("--dest", type=Path, default=Path("data/models/voice"))
    args = parser.parse_args()

    wanted = []
    for item in items:
        if item["set"] in args.sets:
            path = args.dest / item["file"]
            if ready(item, args.dest):
                print(f"ready     {item['file']}")
            else:
                wanted.append((item, path))
                print(f"download  {item['file']}  {int(item['bytes']) / 1e6:.1f} MB")
    if not wanted:
        print("Everything is already here.")
        return 0
    total = sum(int(item["bytes"]) for item, _ in wanted) / 1e6
    if input(f"Download {total:.0f} MB to {args.dest}? Type yes: ").strip().lower() != "yes":
        print("Nothing was downloaded.")
        return 1
    for item, path in wanted:
        fetch(item, path)
        if "unpack" in item:
            try:
                unpack(item, path, args.dest)
            finally:
                path.unlink()
        print(f"verified  {item['file']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
