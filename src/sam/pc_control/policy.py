"""What the user has allowed. Everything is off until the user turns it on.

Only the settings file can widen a policy, and only the user's own commands write that file.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sam.pc_control.errors import BlockedError, NotAllowedError, PCControlError
from sam.pc_control.model import Risk

AREAS = {
    "system": "look at CPU, memory, disks, network, and startup apps",
    "apps": "list apps, and open, switch, or close the ones you allowed",
    "files": "work with files in the folders you allowed",
    "documents": "read and write documents in the folders you allowed",
    "browser": "open the websites you allowed",
    "development": "inspect projects, open VS Code, and run tests",
    "terminal": "run commands from a short list of known ones",
    "settings": "change a few reversible Windows settings",
    "screen": "take one picture of the screen or a window when you ask, and read it",
    "input": "press a button or fill in a field in an app, each time after your typed yes",
    "camera": "take one picture with the camera, each time after your typed yes",
    "phone": "exchange files with the phones you paired, and see their battery",
    "home": "see and switch the smart-home devices you allowed",
}
ACCESS = ("read", "write", "run")  # Each level includes the ones before it.
CONFIRM = ("changes", "everything")
OPEN_APPS = ("listed", "any")  # "any": every installed app, and without a question.
SITE_RE = re.compile(
    r"(?=.{1,253}\Z)(?:localhost|(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62})\Z"
)

_RESERVED_RE = re.compile(
    r"(?:con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])(?:\..*)?\Z"
)
_SENSITIVE_RE = re.compile(
    r"(?:\.env(?:\..*)?|\.?envrc|.*\.(?:pem|key|pfx|p12|ppk|kdbx?|jks|keystore|ovpn|rdp)|"
    r"id_(?:rsa|dsa|ecdsa|ed25519).*|\.netrc|_netrc|\.npmrc|\.pypirc|\.git-credentials|"
    r"(?:credentials?|secrets?|tokens?|passwords?)(?:\.[a-z0-9]+)?|"
    r"login data.*|cookies.*|web data|key[34]\.db|logins\.json|wallet\.dat|ntuser\.dat.*)\Z"
)
_PRIVATE_FOLDERS = frozenset(
    (".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker", ".git", "$recycle.bin",
     "system volume information")
)  # fmt: skip


def same(path: Path | str) -> str:
    return os.path.normcase(os.path.normpath(path))


def inside(path: Path | str, folder: Path | str) -> bool:
    """True if `path` is `folder` or lies in it. Both must be real, absolute paths."""
    child, parent = same(path), same(folder)
    return child == parent or child.startswith(parent.rstrip("\\/") + os.sep)


def is_sensitive(path: Path) -> bool:
    """True for files that usually hold passwords or keys."""
    parts = [part.lower() for part in path.parts]
    return bool(_SENSITIVE_RE.match(parts[-1])) or any(p in _PRIVATE_FOLDERS for p in parts)


@dataclass(frozen=True, slots=True)
class Protected:
    """Places that stay closed even inside an allowed folder."""

    closed: tuple[Path, ...] = ()
    read_only: tuple[Path, ...] = ()

    @classmethod
    def usual(cls, sam_root: Path) -> Protected:
        """Windows, installed programs, private app data, and SAM's own rules and memory."""
        names = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData",
                 "APPDATA", "LOCALAPPDATA")  # fmt: skip
        places = [Path(value) for name in names if (value := os.environ.get(name))]
        places.append(Path.home() / "AppData")
        places += [sam_root / name for name in ("data", "config", "logs", "backups")]
        closed = {same(os.path.realpath(place)): Path(os.path.realpath(place)) for place in places}
        return cls(tuple(closed.values()), (Path(os.path.realpath(sam_root)),))

    def covers(self, real: Path) -> bool:
        return any(inside(real, place) for place in self.closed)


@dataclass(frozen=True, slots=True)
class Folder:
    path: Path
    access: str = "read"

    def allows(self, access: str) -> bool:
        return ACCESS.index(self.access) >= ACCESS.index(access)


def plain_path(text: str) -> Path:
    """Turn what the user wrote into an absolute path, and refuse Windows path tricks."""
    text = text.strip().strip('"').strip()
    if text == "~" or text.startswith(("~/", "~\\")):
        text = str(Path.home()) + text[1:]
    text = text.replace("/", "\\")
    if text.startswith("\\\\"):
        raise BlockedError("Network and device paths are not supported.")
    if not re.match(r"[A-Za-z]:\\", text):
        raise PCControlError(f"Please give the full path, such as C:\\Users\\you\\{text[:40]}")
    parts = [part for part in text[3:].split("\\") if part]
    for part in parts:
        if part in (".", ".."):
            raise BlockedError("The path must not contain '.' or '..'.")
        if part[-1] in ". " or any(c in '<>:"|?*' or ord(c) < 32 for c in part):
            raise BlockedError(f"Windows does not allow the name {part[:60]!r}.")
        if _RESERVED_RE.match(part.lower()):
            raise BlockedError(f"{part!r} is a reserved Windows name.")
    return Path(text[:3], *parts)


def check_folder(text: str, protected: Protected) -> Path:
    """Check a folder before the user allows it. Too wide or private ones are refused."""
    path = plain_path(text)
    if not path.is_dir():
        raise PCControlError(f"There is no folder {path}")
    real = Path(os.path.realpath(path))
    if len(real.parts) == 1 or inside(os.path.realpath(Path.home()), real):
        raise BlockedError("That is too much at once. Please allow a folder inside it.")
    if protected.covers(real) or is_sensitive(real):
        raise BlockedError(f"{real} is protected.")
    return real


def check_site(text: str) -> str:
    """Return the host of a website name or address."""
    text = text.strip().lower()
    host = (urlsplit(text).hostname or "") if "://" in text else text.rstrip("/")
    host = host.removeprefix("www.")
    if not SITE_RE.match(host):
        raise PCControlError("Please give a website name such as wikipedia.org")
    return host


@dataclass(frozen=True, slots=True)
class Policy:
    enabled: bool = False
    permissions: frozenset[str] = frozenset()
    confirm_everything: bool = False
    open_any_app: bool = False
    approval_s: float = 120.0
    folders: tuple[Folder, ...] = ()
    apps: frozenset[str] = frozenset()  # Names in lower case.
    sites: tuple[str, ...] = ()
    online: bool = False
    phones: Mapping[str, str] = field(default_factory=dict)  # Serial number -> name.
    home_address: str = ""
    home_devices: Mapping[str, str] = field(default_factory=dict)  # Id -> name.
    workflows: Mapping[str, Any] = field(default_factory=dict)
    protected: Protected = Protected()

    @classmethod
    def from_config(cls, config: Mapping[str, Any], protected: Protected) -> Policy:
        pc = config.get("pc", {})
        return cls(
            enabled=pc.get("enabled") is True,
            permissions=frozenset(k for k, on in pc.get("permissions", {}).items() if on is True),
            confirm_everything=pc.get("confirm") != "changes",
            open_any_app=pc.get("open_apps") == "any",
            approval_s=float(pc.get("approval_seconds", 120)),
            folders=tuple(
                Folder(Path(item["path"]), item["access"]) for item in pc.get("folders", [])
            ),
            apps=frozenset(name.casefold() for name in pc.get("apps", [])),
            sites=tuple(pc.get("sites", [])),
            online=config.get("modes", {}).get("network_mode") == "online_approved",
            phones=pc.get("phones", {}),
            home_address=str(pc.get("home", {}).get("address", "")),
            home_devices=pc.get("home", {}).get("devices", {}),
            workflows=pc.get("workflows", {}),
            protected=protected,
        )

    @property
    def opens_any_app(self) -> bool:
        return self.enabled and self.open_any_app and "apps" in self.permissions

    def needs_yes(self, action: str, risk: Risk) -> bool:
        """Every change needs a yes. The one exception is opening an app, if the user chose that."""
        if self.confirm_everything:
            return True
        if action == "apps.open" and risk == Risk.LOW and self.opens_any_app:
            return False
        return risk > Risk.READ

    def require(self, permission: str) -> None:
        if not self.enabled:
            raise NotAllowedError("PC control is off. You can turn it on with: sam pc on")
        if permission not in self.permissions:
            raise NotAllowedError(
                f"I don't have the '{permission}' permission. You can give it with: "
                f"sam pc allow {permission}"
            )

    def path(self, text: str, access: str = "read") -> Path:
        """Return the real path if the user allowed this access to it."""
        path = plain_path(text)
        real = Path(os.path.realpath(path))
        folder = self._folder_of(real)
        if self.protected.covers(real):
            raise BlockedError(f"{real} is protected.")
        if folder is None or not folder.allows(access):
            raise NotAllowedError(
                f"I may not {access} in {real.parent if folder is None else folder.path}. "
                f'You can allow it with: sam pc folder add "PATH" --access {access}'
            )
        if is_sensitive(real):
            raise BlockedError(f"{real.name} may hold passwords or keys, so I leave it alone.")
        if access == "write":
            if any(inside(real, place) for place in self.protected.read_only):
                raise BlockedError("I never change my own program folder.")
            if same(real) != same(path) and not self._only_root_differs(path, real, folder):
                raise BlockedError("The path goes through a link or a short name.")
        return real

    @staticmethod
    def _only_root_differs(path: Path, real: Path, folder: Folder) -> bool:
        """True if the only link is above the folder that the user allowed."""
        rest = real.relative_to(Path(os.path.realpath(folder.path)))
        above = path
        for _ in rest.parts:
            above = above.parent
        return same(above / rest) == same(path) and same(os.path.realpath(above)) == same(
            os.path.realpath(folder.path)
        )

    def _folder_of(self, real: Path) -> Folder | None:
        """The innermost allowed folder decides, so a narrower rule wins."""
        found = [f for f in self.folders if inside(real, os.path.realpath(f.path))]
        return max(found, key=lambda f: len(f.path.parts), default=None)

    def readable(self, real: Path) -> bool:
        """True if a file found while walking through a folder may be looked at."""
        return not self.protected.covers(real) and not is_sensitive(real)

    def allows_host(self, host: str) -> bool:
        host = host.lower().rstrip(".")
        return any(host == site or host.endswith("." + site) for site in self.sites)
