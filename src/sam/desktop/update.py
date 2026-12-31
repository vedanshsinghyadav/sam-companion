"""Updates that the user asks for: look, download, check, try, and only then use.

Nothing here runs by itself. A new version is put next to the old one, so going back is easy, and
the starter goes back on its own if the new one never gets its window open.

The limit of these checks: the file must be the one that GitHub lists for this project. There is
no separate signature, so whoever controls the project's GitHub account controls the updates.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import http.client
import io
import json
import logging
import os
import re
import shutil
import subprocess  # nosec B404  # Only runs SAM's own Python for the trial.
import sys
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.parser import Parser
from importlib import metadata
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import sam
from sam.core.errors import SamError
from sam.desktop.install import (
    app_folder,
    check_home,
    install_from_source,
    remove_versions,
    windowed_python,
    write_launcher,
)
from sam.desktop.launcher import (
    folder_of,
    read_state,
    runs_source,
    source_version,
    version_key,
    write_state,
)

logger = logging.getLogger(__name__)

REPOSITORY = "vedanshsinghyadav/sam-companion"
_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
_FILES = f"https://github.com/{REPOSITORY}/releases/download/"
_FILE_HOSTS = ("github.com", "release-assets.githubusercontent.com",
               "objects.githubusercontent.com")  # fmt: skip
_MAX_BYTES = 40 * 2**20
_MAX_UNPACKED = 200 * 2**20
_KEPT = 3
_TRIAL_S = 90
_VERSION = re.compile(r"\d+\.\d+\.\d+\Z")


class UpdateError(SamError):
    """An update was not used. The version before stays as it is."""


@dataclass(frozen=True, slots=True)
class Release:
    version: str
    size: int
    sha256: str
    url: str
    page: str

    @property
    def is_newer(self) -> bool:
        return version_key(self.version) > version_key(sam.__version__)


Get = Callable[[str, int], bytes]


def _get(url: str, most: int) -> bytes:
    """Fetch over HTTPS from GitHub only. A redirect to another place is refused."""
    for _ in range(4):
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in ("api.github.com", *_FILE_HOSTS):
            raise UpdateError("The download led to a place that is not GitHub. Nothing was used.")
        connection = http.client.HTTPSConnection(parts.hostname, timeout=20)
        try:
            path = parts.path + (f"?{parts.query}" if parts.query else "")
            connection.request("GET", path, headers={"User-Agent": "SAM", "Accept": "*/*"})
            answer = connection.getresponse()
            if answer.status in (301, 302, 303, 307, 308):
                url = answer.getheader("Location") or ""
                continue
            if answer.status == 404:
                raise UpdateError("There is no released version yet.")
            if answer.status != 200:
                raise UpdateError(f"GitHub answered with {answer.status}. Please try later.")
            data = answer.read(most + 1)
            if len(data) > most:
                raise UpdateError("The file is larger than an update can be. Nothing was used.")
            return data
        except (OSError, http.client.HTTPException) as exc:
            raise UpdateError(
                f"GitHub could not be reached ({type(exc).__name__}). Nothing was changed."
            ) from exc
        finally:
            connection.close()
    raise UpdateError("The download was redirected too often.")


def look(get: Get = _get) -> Release:
    """Ask GitHub for the newest release. Sends nothing about the user."""
    try:
        data = json.loads(get(_API, 2**20))
        version = str(data["tag_name"]).removeprefix("v")
        if not _VERSION.match(version):
            raise UpdateError("The newest release has no usable version number.")
        name = f"sam_companion-{version}-py3-none-any.whl"
        page = f"https://github.com/{REPOSITORY}/releases/tag/v{version}"
        asset = next((a for a in data["assets"] if a["name"] == name), None)
        if asset is None:
            return Release(version, 0, "", "", page)
        kind, _, digest = str(asset.get("digest") or "").partition(":")
        url = str(asset["browser_download_url"])
        if kind != "sha256" or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise UpdateError("GitHub gave no checksum for the update, so it is not used.")
        if url != f"{_FILES}v{version}/{name}":
            raise UpdateError("The update is not where it should be, so it is not used.")
        return Release(version, int(asset["size"]), digest, url, page)
    except (ValueError, KeyError, TypeError) as exc:
        raise UpdateError("GitHub gave an answer that SAM does not understand.") from exc


def download(release: Release, home: Path, get: Get = _get) -> Path:
    """Fetch the file and compare its checksum. Runs nothing."""
    if not release.is_newer:
        raise UpdateError("You already have the newest version.")
    if not release.url:
        raise UpdateError("This release has no file for updates. See its page on GitHub.")
    check_home(home)
    data = get(release.url, _MAX_BYTES)
    if hashlib.sha256(data).hexdigest() != release.sha256:
        raise UpdateError("The checksum is wrong, so the file was thrown away.")
    folder = app_folder(home) / "downloads"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / release.url.rsplit("/", 1)[-1]
    target.write_bytes(data)
    return target


def check_package(package: Path) -> str:
    """Check every file of a package and what it needs. Returns its version."""
    try:
        with zipfile.ZipFile(package) as file:
            infos = [i for i in file.infolist() if not i.is_dir()]
            if sum(i.file_size for i in infos) > _MAX_UNPACKED or len(infos) > 5000:
                raise UpdateError("The package is too large.")
            names = [i.filename for i in infos]
            if len({n.casefold() for n in names}) != len(names):
                raise UpdateError("The package names a file twice.")
            for info in infos:
                _check_name(info)
            data = {n: file.read(n) for n in names}
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise UpdateError("The package is damaged.") from exc
    info_folder = next((n.split("/")[0] for n in names if n.endswith(".dist-info/METADATA")), "")
    fields = Parser().parsestr(data.get(f"{info_folder}/METADATA", b"").decode("utf-8", "replace"))
    version = str(fields["Version"] or "")
    if fields["Name"] != "sam-companion" or not _VERSION.match(version):
        raise UpdateError("This is not a package of SAM.")
    if info_folder != f"sam_companion-{version}.dist-info":
        raise UpdateError("The package contradicts itself about its version.")
    _check_record(data, f"{info_folder}/RECORD")
    said = re.search(rb'__version__ = "([^"]+)"', data.get("sam/__init__.py", b""))
    if said is None or said[1].decode() != version:
        raise UpdateError("The package contradicts itself about its version.")
    _check_needs(fields)
    return version


def _check_name(info: zipfile.ZipInfo) -> None:
    path = PurePosixPath(info.filename)
    is_link = info.external_attr >> 16 & 0o170000 == 0o120000
    plain = re.fullmatch(r"[A-Za-z0-9_./-]+", info.filename) and ".." not in path.parts
    home = path.parts[0] if path.parts else ""
    inside = home == "sam" or re.fullmatch(r"sam_companion-[\d.]+\.dist-info", home)
    if path.is_absolute() or not plain or is_link or not inside or len(path.parts) < 2:
        raise UpdateError("The package contains a file that does not belong into it.")


def _check_record(data: dict[str, bytes], record: str) -> None:
    listed = {row[0]: row[1] for row in csv.reader(io.StringIO(data.get(record, b"").decode()))
              if len(row) == 3}  # fmt: skip
    if set(listed) != set(data):
        raise UpdateError("The package and its list of files do not agree.")
    for name, content in data.items():
        found = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
        if name != record and listed[name] != f"sha256={found}":
            raise UpdateError("A file in the package was changed.")


def _check_needs(fields: Any) -> None:
    """The other programs must already be here: an update never installs any by itself."""
    here = f"{sys.version_info[0]}.{sys.version_info[1]}"
    if not _fits(here, str(fields["Requires-Python"] or "")):
        raise UpdateError(f"The new version needs another Python than {here}.")
    for need in fields.get_all("Requires-Dist") or []:
        base, _, condition = need.partition(";")
        found = re.fullmatch(r"\s*([A-Za-z0-9._-]+)\s*\(?([^)]*)\)?\s*", base)
        if found is None:
            raise UpdateError("The package has a need that SAM does not understand.")
        try:
            have = metadata.version(found[1])
        except metadata.PackageNotFoundError:
            if condition.strip():  # An optional part that is not installed here.
                continue
            have = ""
        if not condition.strip().startswith('extra == "dev"') and not _fits(have, found[2]):
            raise UpdateError(
                f"The new version needs {found[1]} {found[2]}, and you have {have or 'none'}. "
                "Please run 'Install SAM.cmd' of the new version."
            )


def _fits(have: str, wanted: str) -> bool:
    """Compare versions such as `>=6.0,<8.0`. Unknown signs count as not fitting."""
    if not have:
        return False

    def key(text: str) -> tuple[int, ...]:
        return (*version_key(text), 0, 0, 0)[:3]

    for part in filter(None, (p.strip() for p in wanted.split(","))):
        found = re.fullmatch(r"(>=|<=|==|<|>)\s*([\d.]+)", part)
        if found is None:
            return False
        a, b = key(have), key(found[2])
        if not {">=": a >= b, "<=": a <= b, "==": a == b, "<": a < b, ">": a > b}[found[1]]:
            return False
    return True


def back_up(home: Path) -> Path:
    """Copy the settings and the encrypted memory. The memory stays encrypted in the copy."""
    folder = home / "backups" / "before_update"
    while True:
        stamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%S_%f")
        target = folder / f"{stamp}-{sam.__version__}"
        try:
            target.mkdir(parents=True)
            break
        except FileExistsError:  # The clock of Windows does not move at each look.
            time.sleep(0.002)
    config = home / "config" / "local_config.json"
    if config.is_file():
        shutil.copy2(config, target)
    # Not the key of the smart home: whoever disconnects it must not find a copy here.
    if (home / "data" / "memory").is_dir():
        shutil.copytree(home / "data" / "memory", target / "memory")
    for old in sorted(p for p in folder.iterdir() if p.is_dir())[:-_KEPT]:
        shutil.rmtree(old, ignore_errors=True)
    return target


def try_version(home: Path, folder: Path) -> str | None:
    """Start a version once in a process of its own, away from the user's data."""
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; "
        "from sam.desktop.main import main; "
        "raise SystemExit(main(Path(sys.argv[1]), ['--self-test', sys.argv[2]]))"
    )
    config = home / "config" / "local_config.json"
    python = windowed_python(home).with_name("python.exe")
    try:
        done = subprocess.run(  # noqa: S603  # nosec B603
            [str(python), "-I", "-X", "utf8", "-c", code, str(folder), str(config)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_TRIAL_S,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        return type(exc).__name__
    if done.returncode == 0:
        return None
    return (done.stderr.strip().splitlines() or [f"code {done.returncode}"])[-1][:200]


def use_package(package: Path, home: Path, *, first: bool = False) -> str:
    """Unpack a checked package next to the version in use, try it, and switch to it."""
    check_home(home)
    version, app = check_package(package), app_folder(home)
    state = read_state(app)
    installed = str(state["version"]) if folder_of(app, state.get("version")) else ""
    yours = max(sam.__version__, installed, key=version_key)
    if version == installed or not first and version_key(version) <= version_key(yours):
        raise UpdateError(f"Version {version} is not newer than yours ({yours}).")
    target = app / "versions" / version
    temporary = target.with_name(f".{version}.new")
    shutil.rmtree(temporary, ignore_errors=True)
    temporary.mkdir(parents=True)
    try:
        with zipfile.ZipFile(package) as file:
            for name in file.namelist():
                if name.startswith("sam/"):
                    file.extract(name, temporary)
        if problem := try_version(home, temporary):
            raise UpdateError(f"The new version did not pass its trial ({problem}). Yours stays.")
        shutil.rmtree(target, ignore_errors=True)
        os.replace(temporary, target)
    except OSError as exc:
        raise UpdateError(f"The new version could not be saved ({type(exc).__name__}).") from exc
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    backup = back_up(home)
    state = read_state(app)
    before = state.get("version")
    kept = {"chosen": state["chosen"]} if "chosen" in state else {}
    if runs_source(home, state):
        kept = {}
        before = install_from_source(home)  # So that there is something to go back to.
    write_launcher(home)
    write_state(
        app, {"version": version, "previous": before, "trial": True, "tries": 0,
              "backup": backup.name} | kept
    )  # fmt: skip
    remove_versions(app, keep={version, before})
    return version


def confirm_start(home: Path) -> None:
    """This version works: the starter need not go back any more."""
    app = app_folder(home)
    state = read_state(app)
    if state.get("trial") and state.get("version") == sam.__version__:
        state.pop("trial")
        state.pop("tries", None)
        try:
            write_state(app, state)
        except OSError as exc:  # Such as a full disk. The next start confirms it.
            logger.warning("The new version could not be confirmed (%s).", type(exc).__name__)


def can_go_back(home: Path) -> str | None:
    """The version before, if it is still there."""
    app = app_folder(home)
    state = read_state(app)
    # Whoever uses the source code goes back to the version that is installed next to it.
    previous = state.get("version" if runs_source(home, state) else "previous")
    return str(previous) if folder_of(app, previous) else None


def go_back(home: Path) -> str:
    """Use the version before at the next start. Notes are never changed.

    The settings change only if the older version cannot read them. Then the copy from before the
    update is used, and the newer settings are kept as a backup.
    """
    app = app_folder(home)
    state = read_state(app)
    previous = can_go_back(home)
    folder = folder_of(app, previous)
    if previous is None or folder is None:
        raise UpdateError("There is no earlier version to go back to.")
    problem = try_version(home, folder)
    if problem is not None:
        saved = home / "backups" / "before_update" / Path(str(state.get("backup"))).name
        old = saved / "local_config.json"
        if "settings" not in problem or not old.is_file():
            raise UpdateError(f"Version {previous} does not start any more ({problem}).")
        from sam.core.config import ConfigManager
        from sam.core.paths import ProjectPaths

        paths = ProjectPaths.from_root(home)
        ConfigManager(
            paths.local_config_file, default_config_path=paths.default_config_file,
            backups_dir=paths.backups_dir / "config",
        ).backup_existing()  # fmt: skip
        shutil.copyfile(old, paths.local_config_file)
    # The version left now stays there to come back to. Source code has no such place.
    left = state.get("previous" if runs_source(home, state) else "version")
    chosen = {"chosen": source} if (source := source_version(home)) else {}
    write_state(app, {"version": previous, "previous": left} | chosen)
    return previous
