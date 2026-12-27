"""Build SAM's package (a normal Python wheel) for a release. Needs only Python itself.

    python tools/build_package.py [FOLDER]

The same source always gives the same file, so anybody can build it again and compare.
"""

from __future__ import annotations

import base64
import hashlib
import subprocess  # nosec B404  # Only asks git which files belong to SAM.
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_STAMP = (2020, 1, 1, 0, 0, 0)


def _files(root: Path) -> list[str]:
    """Only files that git knows, so that nothing private gets in by accident."""
    listed = subprocess.run(  # noqa: S603  # nosec B603 B607
        ["git", "ls-files", "src/sam"], cwd=root, capture_output=True, text=True, check=True  # noqa: S607
    ).stdout.split("\n")  # fmt: skip
    return sorted(name for name in listed if name)


def build(target: Path, *, root: Path = ROOT, version: str = "") -> Path:
    """Write the package into the folder `target`. Tests may ask for another version."""
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    real = str(project["version"])
    version = version or real
    needs = [f"Requires-Dist: {need}" for need in project["dependencies"]]
    for extra, items in project["optional-dependencies"].items():
        needs.append(f"Provides-Extra: {extra}")
        needs += [f'Requires-Dist: {item} ; extra == "{extra}"' for item in items]
    info = f"sam_companion-{version}.dist-info"
    head = [
        "Metadata-Version: 2.1", f"Name: {project['name']}", f"Version: {version}",
        f"Summary: {project['description']}", f"Requires-Python: {project['requires-python']}",
        *needs, "", "",
    ]  # fmt: skip
    data = {}
    for name in _files(root):
        content = (root / name).read_bytes()
        if name.endswith((".py", ".json", ".ps1")):
            content = content.replace(b"\r\n", b"\n")  # The same on every computer.
        data[name.removeprefix("src/")] = content
    if version != real:
        said = data["sam/__init__.py"]
        data["sam/__init__.py"] = said.replace(f'"{real}"'.encode(), f'"{version}"'.encode())
    data[f"{info}/METADATA"] = "\n".join(head).encode()
    data[f"{info}/WHEEL"] = (
        b"Wheel-Version: 1.0\nGenerator: sam build_package\nRoot-Is-Purelib: true\n"
        b"Tag: py3-none-any\n"
    )
    scripts = "".join(f"{name} = {goal}\n" for name, goal in project["scripts"].items())
    data[f"{info}/entry_points.txt"] = f"[console_scripts]\n{scripts}".encode()
    lines = []
    for name, content in data.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=")
        lines.append(f"{name},sha256={digest.decode()},{len(content)}")
    data[f"{info}/RECORD"] = "\n".join([*lines, f"{info}/RECORD,,", ""]).encode()
    target.mkdir(parents=True, exist_ok=True)
    package = target / f"sam_companion-{version}-py3-none-any.whl"
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as file:
        for name, content in data.items():
            entry = zipfile.ZipInfo(name, _STAMP)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            file.writestr(entry, content)
    return package


if __name__ == "__main__":
    made = build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist")
    print(f"{made}\n{made.stat().st_size} bytes\nsha256 "
          f"{hashlib.sha256(made.read_bytes()).hexdigest()}")  # fmt: skip
