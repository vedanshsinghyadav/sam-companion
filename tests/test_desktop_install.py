"""V11.8 and V11.9: starting, shortcuts, updates, going back, and noticing crashes.

Everything happens in temporary folders. No test touches the real desktop, the real Start menu,
the registry, or the network.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import tomllib
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import sam
from sam.avatar.expressions import Expression
from sam.cli.main import main as cli
from sam.core.app import SamApp
from sam.desktop import health, install, launcher, native, update
from sam.desktop.main import open_window
from sam.desktop.portrait import as_ppm
from sam.desktop.shortcuts import make_shortcut
from sam.desktop.update import Release, UpdateError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_package  # noqa: E402

OLD, NEW = "9.9.8", "9.9.9"
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="The program needs Windows")


@pytest.fixture(scope="module")
def packages(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """This SAM, packed twice with made-up version numbers."""
    folder = tmp_path_factory.mktemp("packages")
    return {v: build_package.build(folder, version=v) for v in (OLD, NEW)}


def _repack(
    package: Path, target: Path, changes: dict[str, bytes | None], *, honest: bool = True
) -> Path:
    """Change files in a package. An honest one also has a correct list of its files."""
    with zipfile.ZipFile(package) as file:
        data = {n: file.read(n) for n in file.namelist()}
    for name, content in changes.items():
        if content is None:
            del data[name]
        else:
            data[name] = content
    record = next(n for n in data if n.endswith("/RECORD"))
    if honest:
        lines = [f"{record},,"]
        for name, content in data.items():
            if name != record:
                code = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=")
                lines.append(f"{name},sha256={code.decode()},{len(content)}")
        data[record] = "\n".join(lines).encode()
    result = target / package.name
    with zipfile.ZipFile(result, "w") as file:
        for name, content in data.items():
            file.writestr(name, content)
    return result


@pytest.fixture()
def home(tmp_path: Path) -> Path:
    """A folder with settings and data of a user, and an older SAM as source code."""
    root = tmp_path / "home"
    (root / "config").mkdir(parents=True)
    (root / "config" / "local_config.json").write_text(
        json.dumps({"personality": {"warmth": "warm"}}), encoding="utf-8"
    )
    (root / "data" / "memory").mkdir(parents=True)
    (root / "data" / "memory" / "memory.db").write_bytes(b"encrypted notes")
    (root / "src" / "sam").mkdir(parents=True)
    (root / "src" / "sam" / "__init__.py").write_text('__version__ = "1.0.0"\n')
    return root


def _user_files(home: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(home)): p.read_bytes()
        for folder in ("config", "data")
        for p in (home / folder).rglob("*") if p.is_file()
    }  # fmt: skip


# The package


def test_a_package_is_the_same_each_time_and_complete(
    packages: dict[str, Path], tmp_path: Path
) -> None:
    again = build_package.build(tmp_path, version=NEW)
    assert again.read_bytes() == packages[NEW].read_bytes()
    with zipfile.ZipFile(again) as file:
        names = set(file.namelist())
    assert {"sam/desktop/sam.ico", "sam/desktop/sam-live.ico", "sam/desktop/launcher.py",
            "sam/vision/worker.ps1", "sam/personality/constitution.json"} <= names  # fmt: skip
    assert not [n for n in names if "local_config" in n or "__pycache__" in n or "data/" in n]
    assert update.check_package(again) == NEW


META = f"sam_companion-{NEW}.dist-info/METADATA"


@pytest.mark.parametrize(
    ("changes", "honest", "words"),
    [
        ({"sam/__init__.py": b"print('changed')"}, False, "was changed"),
        ({"sam/extra.py": b""}, False, "do not agree"),
        ({"sam/core/app.py": None}, False, "do not agree"),
        ({"../evil.py": b""}, True, "does not belong"),
        ({"sam/../../evil.py": b""}, True, "does not belong"),
        ({"/sam/evil.py": b""}, True, "does not belong"),
        ({"C:/sam/evil.py": b""}, True, "does not belong"),
        ({"other/evil.py": b""}, True, "does not belong"),
        ({"evil.pth": b"import os"}, True, "does not belong"),
        ({"SAM/__init__.py": b""}, True, "twice"),
        ({"sam/__init__.py": b'__version__ = "1.2.3"'}, True, "contradicts itself"),
        ({META: b"Name: other\nVersion: 9.9.9\n"}, True, "not a package of SAM"),
        ({META: b"Name: sam-companion\nVersion: 9.9.7\n"}, True, "contradicts itself"),
        ({META: b"Name: sam-companion\nVersion: 9.9.9\nRequires-Python: >=3.99\n"}, True,
         "another Python"),
        ({META: b"Name: sam-companion\nVersion: 9.9.9\nRequires-Python: >=3.12\n"
                b"Requires-Dist: not-there-at-all>=1.0\n"}, True, "you have none"),
        ({META: b"Name: sam-companion\nVersion: 9.9.9\nRequires-Python: >=3.12\n"
                b"Requires-Dist: psutil>=99.0\n"}, True, "needs psutil"),
        ({META: b"Name: sam-companion\nVersion: 9.9.9\nRequires-Python: >=3.12\n"
                b"Requires-Dist: evil @ https://example.com/evil.whl\n"}, True,
         "you have none"),
    ],
)  # fmt: skip
def test_a_bad_package_is_refused(
    packages: dict[str, Path], tmp_path: Path, home: Path,
    changes: dict[str, bytes | None], honest: bool, words: str,
) -> None:  # fmt: skip
    bad = _repack(packages[NEW], tmp_path, changes, honest=honest)
    with pytest.raises(UpdateError, match=words):
        update.use_package(bad, home)
    assert not (home / "app").exists()


def test_a_link_or_a_damaged_file_is_refused(packages: dict[str, Path], tmp_path: Path) -> None:
    link = tmp_path / "link.whl"
    shutil.copy(packages[NEW], link)
    info = zipfile.ZipInfo("sam/link.py")
    info.external_attr = 0o120777 << 16
    with zipfile.ZipFile(link, "a") as file:
        file.writestr(info, "C:/Windows")
    with pytest.raises(UpdateError, match="does not belong"):
        update.check_package(link)
    broken = tmp_path / "broken.whl"
    broken.write_bytes(packages[NEW].read_bytes()[:-500])
    with pytest.raises(UpdateError, match="damaged"):
        update.check_package(broken)


# Looking and downloading


def _answer(version: str = NEW, **changes: Any) -> dict[str, Any]:
    name = f"sam_companion-{version}-py3-none-any.whl"
    asset = {
        "name": name, "size": 10, "digest": "sha256:" + hashlib.sha256(b"package").hexdigest(),
        "browser_download_url": f"{update._FILES}v{version}/{name}",
    }  # fmt: skip
    return {"tag_name": f"v{version}", "assets": [asset | changes]}


def _get(answer: Any, data: bytes = b"package") -> Callable[[str, int], bytes]:
    return lambda url, _most: json.dumps(answer).encode() if "api." in url else data


def test_looking_finds_the_newest_release(home: Path) -> None:
    found = update.look(_get(_answer()))
    assert found.version == NEW and found.is_newer
    assert not update.look(_get(_answer("0.0.1"))).is_newer
    without = _answer() | {"assets": []}
    assert update.look(_get(without)).url == ""
    with pytest.raises(UpdateError, match="no file for updates"):
        update.download(update.look(_get(without)), home)


@pytest.mark.parametrize(
    ("answer", "words"),
    [
        (_answer(digest=None), "no checksum"),
        (_answer(digest="md5:123"), "no checksum"),
        (_answer(browser_download_url="https://example.com/x.whl"), "not where it should be"),
        (_answer() | {"tag_name": "latest"}, "no usable version"),
        (_answer() | {"tag_name": "v../../x"}, "no usable version"),
        ([], "does not understand"),
        ({"tag_name": "v9.9.9"}, "does not understand"),
    ],
)
def test_a_strange_answer_is_not_used(answer: Any, words: str) -> None:
    with pytest.raises(UpdateError, match=words):
        update.look(_get(answer))


def test_a_download_is_compared_with_its_checksum(home: Path) -> None:
    release = update.look(_get(_answer()))
    with pytest.raises(UpdateError, match="checksum is wrong"):
        update.download(release, home, _get(_answer(), b"something else"))
    assert not (home / "app").exists()
    assert update.download(release, home, _get(_answer())).read_bytes() == b"package"
    old = Release("0.0.1", 1, release.sha256, release.url, release.page)
    with pytest.raises(UpdateError, match="already have"):
        update.download(old, home, _get(_answer()))


class _Connection:
    """Answers like GitHub, one answer after the other."""

    answers: list[tuple[int, str, bytes]] = []
    asked: list[tuple[str, str]] = []

    def __init__(self, host: str, timeout: float) -> None:
        self._host = host

    def request(self, _method: str, path: str, headers: dict[str, str]) -> None:
        self.asked.append((self._host, path))
        assert headers == {"User-Agent": "SAM", "Accept": "*/*"}  # Nothing about the user.

    def getresponse(self) -> Any:
        status, place, data = self.answers.pop(0)

        class Answer:
            def __init__(self) -> None:
                self.status = status

            def getheader(self, _name: str) -> str:
                return place

            def read(self, most: int) -> bytes:
                return data[:most]

        return Answer()

    def close(self) -> None:
        pass


@pytest.mark.parametrize(
    ("answers", "words"),
    [
        ([(302, "https://example.com/x", b"")], "not GitHub"),
        ([(302, "http://github.com/x", b"")], "not GitHub"),
        ([(302, "https://github.com.example.com/x", b"")], "not GitHub"),
        ([(302, "https://github.com/x", b"")] * 4, "too often"),
        ([(404, "", b"")], "no released version"),
        ([(500, "", b"")], "answered with 500"),
        ([(200, "", b"x" * 11)], "larger"),
    ],
)
def test_the_download_stays_at_github(
    monkeypatch: pytest.MonkeyPatch, answers: list[tuple[int, str, bytes]], words: str
) -> None:
    monkeypatch.setattr(update.http.client, "HTTPSConnection", _Connection)
    monkeypatch.setattr(_Connection, "answers", list(answers))
    monkeypatch.setattr(_Connection, "asked", [])
    with pytest.raises(UpdateError, match=words):
        update._get("https://github.com/a", 10)
    assert {host for host, _ in _Connection.asked} == {"github.com"}


# Updating and going back


def test_update_try_confirm_and_go_back(
    packages: dict[str, Path], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _user_files(home)
    app = home / "app"
    assert update.use_package(packages[OLD], home) == OLD
    monkeypatch.setattr(sam, "__version__", OLD)
    update.confirm_start(home)
    assert update.use_package(packages[NEW], home) == NEW
    state = launcher.read_state(app)
    assert state["version"] == NEW and state["previous"] == OLD and state["trial"]
    assert launcher.choose(home) == app / "versions" / NEW
    assert _user_files(home) == before  # Nothing of the user was changed.
    copies = sorted((home / "backups" / "before_update").iterdir())
    assert (copies[-1] / "memory" / "memory.db").read_bytes() == b"encrypted notes"
    assert (copies[-1] / "local_config.json").is_file()

    monkeypatch.setattr(sam, "__version__", NEW)
    update.confirm_start(home)
    for _ in range(4):  # Now it is the version in use, and no longer on trial.
        assert launcher.choose(home) == app / "versions" / NEW
    assert update.can_go_back(home) == OLD
    assert update.go_back(home) == OLD
    assert launcher.choose(home) == app / "versions" / OLD
    assert _user_files(home) == before
    with pytest.raises(UpdateError, match="not newer"):
        update.use_package(packages[OLD], home)


def test_a_version_that_never_opens_is_left_again(packages: dict[str, Path], home: Path) -> None:
    update.use_package(packages[NEW], home)
    chosen = [launcher.choose(home) for _ in range(4)]
    new, old = (home / "app" / "versions" / v for v in (NEW, "1.0.0"))
    assert chosen == [new, new, old, old]
    assert launcher.read_state(home / "app") == {"version": "1.0.0", "failed": NEW}


def test_a_version_that_fails_its_trial_is_not_used(
    packages: dict[str, Path], home: Path, tmp_path: Path
) -> None:
    before = _user_files(home)
    bad = _repack(
        packages[NEW], tmp_path, {"sam/desktop/service.py": b"raise RuntimeError('oh no')"}
    )
    with pytest.raises(UpdateError, match="did not pass its trial.*oh no"):
        update.use_package(bad, home)
    assert launcher.choose(home) == home / "src"
    assert not list((home / "app" / "versions").iterdir())
    assert _user_files(home) == before


def test_going_back_brings_back_settings_the_old_version_can_read(
    packages: dict[str, Path], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    update.use_package(packages[OLD], home)
    monkeypatch.setattr(sam, "__version__", OLD)
    update.use_package(packages[NEW], home)
    config = home / "config" / "local_config.json"
    good = config.read_bytes()
    newer = json.dumps({"schema_version": 9999, "personality": {"warmth": "warm"}})
    config.write_text(newer, encoding="utf-8")
    assert update.go_back(home) == OLD
    assert config.read_bytes() == good
    kept = [p.read_text(encoding="utf-8") for p in (home / "backups" / "config").glob("*.bak")]
    assert newer in kept


def test_only_a_few_backups_are_kept(home: Path) -> None:
    made = [update.back_up(home) for _ in range(5)]
    assert sorted((home / "backups" / "before_update").iterdir()) == made[-3:]


def test_there_may_be_nothing_to_go_back_to(home: Path) -> None:
    assert update.can_go_back(home) is None
    with pytest.raises(UpdateError, match="no earlier version"):
        update.go_back(home)


# The starter


def test_the_starter_refuses_strange_versions(home: Path) -> None:
    app = home / "app"
    app.mkdir()
    for version in ("..", "../../src", "C:\\x", 5, None, "1.0", ["1.0.0"]):
        launcher.write_state(app, {"version": version})
        assert launcher.choose(home) == home / "src"
    (app / "current.json").write_text("{ broken")
    assert launcher.choose(home) == home / "src"
    shutil.rmtree(home / "src")
    assert launcher.choose(home) is None


def test_newer_source_code_counts_more_than_an_old_copy(home: Path) -> None:
    install.install_from_source(home)
    assert launcher.choose(home) == home / "app" / "versions" / "1.0.0"
    (home / "src" / "sam" / "__init__.py").write_text('__version__ = "1.10.0"\n')
    assert launcher.choose(home) == home / "src"


def test_the_starter_really_starts_an_installed_version(
    packages: dict[str, Path], home: Path
) -> None:
    update.use_package(packages[NEW], home)
    shutil.rmtree(home / "src")
    python = install.windowed_python(home).with_name("python.exe")
    config = home / "config" / "local_config.json"
    done = subprocess.run(  # noqa: S603
        [str(python), str(home / "app" / "launch.pyw"), "--self-test", str(config)],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr


# Shortcuts


def _places(tmp_path: Path) -> dict[str, Path]:
    return {"desktop": tmp_path / "Desk top" / "SAM.lnk", "start_menu": tmp_path / "Start.lnk"}


def test_install_and_uninstall_leave_the_users_files(home: Path, tmp_path: Path) -> None:
    places, before = _places(tmp_path), _user_files(home)
    state = install.install(home, places=places)
    assert state["shortcuts"] == {"desktop": True, "start_menu": True} and state["starter"]
    install.install(home, places=places)  # Again changes nothing bad.
    read = subprocess.run(  # noqa: S603
        ["powershell", "-NoProfile", "-Command",  # noqa: S607
         "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);"
         "$s.TargetPath;$s.Arguments;$s.WorkingDirectory;$s.IconLocation"],
        capture_output=True, text=True, check=True, timeout=60,
        env={**os.environ, "LNK": str(places["desktop"])},
    ).stdout.splitlines()  # fmt: skip
    assert read == [
        str(install.windowed_python(home)), f'"{home / "app" / "launch.pyw"}"', str(home),
        f"{home / 'app' / 'SAM.ico'},0",
    ]  # fmt: skip
    install.uninstall(home, places=places)
    assert not any(p.exists() for p in places.values()) and not (home / "app").exists()
    assert _user_files(home) == before


def test_a_shortcut_of_another_program_stays(home: Path, tmp_path: Path) -> None:
    places = _places(tmp_path)
    install.install(home, places=places)
    make_shortcut(places["desktop"], Path(sys.executable), "", tmp_path, tmp_path, "Other")
    result = install.uninstall(home, places=places)
    assert places["desktop"].exists() and result["not_ours"] == [str(places["desktop"])]
    assert not places["start_menu"].exists()


def test_opening_at_login_can_be_switched(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(install, "known_folder", lambda _name: tmp_path)
    assert not install.login_shortcut().exists()
    install.set_login(home, True)
    assert install.status(home)["opens_at_login"]
    install.set_login(home, False)
    assert not install.login_shortcut().exists()


def test_the_icon_has_all_sizes() -> None:
    data = (Path(install.__file__).parent / "sam.ico").read_bytes()
    kind, count = struct.unpack("<HH", data[2:6])
    sizes = {data[6 + 16 * i] or 256 for i in range(count)}
    assert kind == 1 and {16, 32, 48, 256} <= sizes


def test_her_picture_is_round_and_fits_the_background() -> None:
    picture = as_ppm(40, Expression.SMILING, "#102030", "#ff0000")
    head, pixels = picture[:13], picture[13:]
    assert head == b"P6 40 40 255\n" and len(pixels) == 40 * 40 * 3
    assert pixels[:3] == b"\xff\x00\x00"  # The corner shows what is behind.
    assert len(set(pixels)) > 50  # And there is somebody in the middle.


# One window, the icon by the clock, crashes


def test_a_second_start_calls_the_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = native.OneWindow(tmp_path)
    other = native.OneWindow(tmp_path / "elsewhere")
    assert first.is_first and other.is_first and not first.was_called()
    monkeypatch.setattr("sam.desktop.window.ControlCenter", None)  # It must not get that far.
    assert open_window(tmp_path) == 0
    assert first.was_called() and not first.was_called() and not other.was_called()
    first.close()
    other.close()
    again = native.OneWindow(tmp_path)
    assert again.is_first
    again.close()


def test_the_icon_by_the_clock_answers_and_goes(home: Path) -> None:
    chosen: list[str] = []
    icon = Path(install.__file__).parent / "sam.ico"
    live = icon.with_name("sam-live.ico")
    tray = native.TrayIcon(icon, live, lambda: [("quit", "Quit")], chosen.append)
    if not tray.is_shown:
        pytest.skip("There is no task bar here")
    native._user().PostMessageW(tray._window, native._WM_TRAY, 1, native._LEFT_UP)
    end = time.monotonic() + 5
    while not chosen and time.monotonic() < end:
        time.sleep(0.01)
    tray.close()
    assert chosen == ["show"] and not tray.is_shown and not tray._thread.is_alive()


def test_repeated_crashes_lead_to_a_careful_start(tmp_path: Path) -> None:
    assert health.CrashGuard(tmp_path).begin() is False
    assert health.CrashGuard(tmp_path).begin() is False  # One crash may be chance.
    third = health.CrashGuard(tmp_path)
    assert third.begin() is True and third.crashes == 2
    assert third.settle() is False
    third._began -= 60
    assert third.settle() is True and third.settle() is False
    assert health.CrashGuard(tmp_path).begin() is False
    good = health.CrashGuard(tmp_path)
    good.begin()
    good.end()
    assert health.CrashGuard(tmp_path).begin() is False
    (tmp_path / "desktop_state.json").write_text("{ broken")
    assert health.CrashGuard(tmp_path).begin() is False


def test_a_window_that_does_not_open_says_so(
    temp_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    monkeypatch.setattr(native, "say", lambda _title, text: said.append(text))
    monkeypatch.setattr(native, "be_sharp", lambda: None)

    def broken(*_args: Any, **_more: Any) -> None:
        raise RuntimeError("no screen")

    monkeypatch.setattr("sam.desktop.window.ControlCenter", broken)
    assert open_window(temp_workspace) == 1
    assert "no screen" in said[0]
    again = native.OneWindow(temp_workspace)
    assert again.is_first  # A failed start does not block the next one.
    again.close()


def test_a_report_holds_nothing_private(temp_workspace: Path) -> None:
    config = {
        "pc": {
            "enabled": True,
            "folders": [{"path": str(temp_workspace / "SECRET_FOLDER"), "access": "read"}],
        }
    }
    (temp_workspace / "config" / "local_config.json").write_text(json.dumps(config))
    app = SamApp(root=temp_workspace)
    app.start()
    text = health.report(app)
    app.shutdown()
    assert "SECRET_FOLDER" not in text
    assert str(temp_workspace).casefold() not in text.casefold()
    assert Path.home().name.casefold() not in text.casefold().replace("<home>", "")
    assert sam.__version__ in text and "not shown" in text


# The terminal


def _run(root: Path, *args: str) -> int:
    return cli(["--root", str(root), "--json", "app", *args])


def test_app_commands(
    temp_workspace: Path, tmp_path: Path, packages: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    folder = tmp_path / "known"
    folder.mkdir()
    registry: list[str] = []
    monkeypatch.setattr(install, "known_folder", lambda _name: folder)
    monkeypatch.setattr(install, "_register", lambda _home: registry.append("in"))
    monkeypatch.setattr(install, "_unregister", lambda _home: registry.append("out"))
    source = temp_workspace / "src" / "sam"
    source.mkdir(parents=True)
    (source / "__init__.py").write_text('__version__ = "1.0.0"\n')

    assert _run(temp_workspace, "install") == 0
    assert (folder / "SAM.lnk").is_file()
    assert _run(temp_workspace, "status") == 0
    assert json.loads(capsys.readouterr().out.split("\n}\n")[-2] + "}")["starter"] is True
    # Without a person at the keyboard nothing is updated.
    assert _run(temp_workspace, "update", "--file", str(packages[NEW])) == 1
    assert "nobody said yes" in capsys.readouterr().out
    assert launcher.read_state(temp_workspace / "app") == {}
    assert _run(temp_workspace, "rollback") == 1
    note = tmp_path / "report.txt"
    assert _run(temp_workspace, "report", str(note)) == 0
    assert "SAM report" in note.read_text(encoding="utf-8")
    assert _run(temp_workspace, "uninstall") == 0
    assert not (folder / "SAM.lnk").exists() and registry == ["in", "out"]


# The file for a new computer


def test_the_installer_names_the_real_packages_and_asks_first() -> None:
    text = (ROOT / "Install SAM.cmd").read_text(encoding="utf-8")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    for need in (*project["dependencies"], *project["optional-dependencies"]["voice"]):
        name = need.split(">")[0]
        if name != "piper-tts":  # Another voice, for people who choose it themselves.
            assert f'"{need}"' in text
    lines = text.splitlines()
    for number, line in enumerate(lines):
        if "-m pip install" in line:
            before = lines[:number]
            assert any(before_line.startswith("choice ") for before_line in before[-3:])
    assert "runas" not in text.casefold()


def test_the_installer_runs_where_everything_is_there(home: Path) -> None:
    """The same file, on a copy of SAM. Its last step is pointed to an empty command."""
    text = (ROOT / "Install SAM.cmd").read_text(encoding="utf-8")
    text = text.replace(".venv\\Scripts\\python.exe", sys.executable)
    assert "sam app install" in text
    script = home / "Install SAM.cmd"
    script.write_text(text.replace("sam app install", "sam app status"), encoding="utf-8",
                      newline="\r\n")  # fmt: skip
    shutil.copytree(ROOT / "src" / "sam", home / "src" / "sam", dirs_exist_ok=True)
    done = subprocess.run(  # noqa: S603
        ["cmd", "/c", str(script)], input="N\n\n", capture_output=True, text=True,  # noqa: S607
        timeout=60, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    assert "SAM is installed" in done.stdout and str(home / "src") in done.stdout


# Found by the review before the release


def test_a_foreign_folder_called_app_is_never_touched(home: Path, tmp_path: Path) -> None:
    """The folder `app` next to SAM may be a project of the user."""
    work = home / "app"
    (work / "versions" / "draft").mkdir(parents=True)
    (work / "main.py").write_text("mine")
    with pytest.raises(install.InstallError, match="not from SAM"):
        install.uninstall(home, places=_places(tmp_path))
    install.install(home, places=_places(tmp_path))  # Next to it is fine.
    install.uninstall(home, places=_places(tmp_path))
    assert (work / "main.py").read_text() == "mine" and (work / "versions" / "draft").is_dir()
    assert not (work / "launch.pyw").exists()
    (work / "launch.pyw").write_text("print('mine')")
    with pytest.raises(install.InstallError, match="already uses"):
        install.install(home, places=_places(tmp_path))
    assert (work / "launch.pyw").read_text() == "print('mine')"


def test_a_shortcut_of_something_else_is_not_replaced(home: Path, tmp_path: Path) -> None:
    places = _places(tmp_path)
    make_shortcut(places["desktop"], Path(sys.executable), "", tmp_path, tmp_path, "Other")
    before = places["desktop"].read_bytes()
    with pytest.raises(install.InstallError, match="something else"):
        install.install(home, places=places)
    assert places["desktop"].read_bytes() == before and not (home / "app").exists()
    moved = f'"{tmp_path / "old place" / "app" / "launch.pyw"}"'
    make_shortcut(places["desktop"], Path(sys.executable), moved, tmp_path, tmp_path, "SAM")
    assert install.install(home, places=places)["shortcuts"]["desktop"]


def test_the_login_shortcut_of_another_program_is_not_ours(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(install, "known_folder", lambda _name: tmp_path)
    make_shortcut(install.login_shortcut(), Path(sys.executable), "", tmp_path, tmp_path, "Other")
    assert not install.status(home)["opens_at_login"]
    with pytest.raises(install.InstallError, match="something else"):
        install.set_login(home, True)


def test_only_starts_of_the_window_count_as_tries(packages: dict[str, Path], home: Path) -> None:
    update.use_package(packages[NEW], home)
    new = home / "app" / "versions" / NEW
    assert [launcher.choose(home, count=False) for _ in range(5)] == [new] * 5
    assert launcher.read_state(home / "app")["tries"] == 0
    assert not launcher.window_is_open(home)
    first = native.OneWindow(home)
    assert launcher.window_is_open(home) and not launcher.window_is_open(home / "other")
    first.close()
    assert not launcher.window_is_open(home)


def test_tries_that_cannot_be_counted_use_the_version_before(
    packages: dict[str, Path], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    update.use_package(packages[NEW], home)

    def full(_app: Path, _state: Any) -> None:
        raise OSError("The disk is full")

    monkeypatch.setattr(launcher, "write_state", full)
    assert launcher.choose(home) == home / "app" / "versions" / "1.0.0"


def test_two_starts_do_not_share_a_temporary_file(tmp_path: Path) -> None:
    launcher.write_state(tmp_path, {"version": "1.0.0"})
    (tmp_path / "current.json").unlink()
    (tmp_path / "current.json").mkdir()  # Now it cannot be replaced.
    with pytest.raises(OSError):
        launcher.write_state(tmp_path, {})
    assert [p.name for p in tmp_path.iterdir()] == ["current.json"]


def test_an_old_installed_copy_does_not_hide_what_is_used(
    packages: dict[str, Path], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Source code 1.0.0 was copied, then grew to 9.9.7, and now comes an update."""
    install.install_from_source(home)
    install.install_from_source(home)
    assert launcher.read_state(home / "app") == {"version": "1.0.0", "previous": None}
    (home / "src" / "sam" / "__init__.py").write_text('__version__ = "9.9.7"\n')
    assert launcher.choose(home) == home / "src"
    assert update.can_go_back(home) == "1.0.0"
    update.use_package(packages[NEW], home)
    assert launcher.read_state(home / "app")["previous"] == "9.9.7"
    with pytest.raises(UpdateError, match="not newer than yours"):
        update.use_package(packages[NEW], home)  # Although the old SAM is still running.
    with pytest.raises(UpdateError, match="not newer than yours"):
        update.use_package(packages[OLD], home)
    assert launcher.read_state(home / "app")["previous"] == "9.9.7"


def test_newer_source_code_counts_again_after_going_back(
    packages: dict[str, Path], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    update.use_package(packages[OLD], home)
    monkeypatch.setattr(sam, "__version__", OLD)
    source = home / "src" / "sam" / "__init__.py"
    source.write_text('__version__ = "9.9.10"\n')
    assert launcher.choose(home) == home / "src"
    assert update.go_back(home) == OLD
    assert launcher.choose(home) == home / "app" / "versions" / OLD
    source.write_text('__version__ = "9.9.11"\n')
    assert launcher.choose(home) == home / "src"


def test_the_terminal_uses_the_chosen_version(packages: dict[str, Path], home: Path) -> None:
    update.use_package(packages[NEW], home)
    command = (ROOT / "sam.cmd").read_text(encoding="utf-8")
    script = home / "sam.cmd"
    script.write_text(
        command.replace("%~dp0.venv\\Scripts\\python.exe", sys.executable), encoding="utf-8",
        newline="\r\n",
    )  # fmt: skip

    def version() -> tuple[int, str]:
        done = subprocess.run(  # noqa: S603
            ["cmd", "/c", str(script), "version"], capture_output=True, text=True,  # noqa: S607
            timeout=60, check=False,
        )  # fmt: skip
        return done.returncode, done.stdout + done.stderr

    code, text = version()
    assert code == 0 and NEW in text, text
    assert launcher.read_state(home / "app")["tries"] == 0
    (home / "app" / "launch.pyw").write_text("raise SystemExit('an old starter')")
    code, text = version()  # Falls back to the source code, which is only a stub here.
    assert "an old starter" not in text


def test_the_trial_uses_the_users_own_defaults(home: Path, capfd: Any) -> None:
    from sam.desktop.main import self_test

    config = home / "config" / "local_config.json"
    assert self_test(config) == 0
    older = {"schema_version": 1, "personality": {"warmth": "reserved"}}
    config.with_name("default_config.json").write_text(json.dumps(older), encoding="utf-8")
    assert self_test(config) == 0


def test_the_installer_mends_a_half_made_python_folder() -> None:
    text = (ROOT / "Install SAM.cmd").read_text(encoding="utf-8")
    assert "import pip._internal.commands.install" in text and "-m venv --clear .venv" in text
    voice = next(line for line in text.splitlines() if '"faster-whisper' in line)
    assert voice.endswith("&& goto app")  # Without voice SAM is installed all the same.


def test_a_report_about_wrong_settings_does_not_repeat_names(temp_workspace: Path) -> None:
    config = {"pc": {"workflows": {"HIDDEN_NAME; HIDDEN\nHIDDEN_TOO": {"steps": 5}}},
              "companion": {"custom_modes": {"HIDDEN_MODE": {"manner": 7}}},
              "voice": {"wake": {"phrases": {"HIDDEN_WORD": 1}}}}  # fmt: skip
    (temp_workspace / "config" / "local_config.json").write_text(json.dumps(config))
    app = SamApp(root=temp_workspace)
    app.start()
    text = health.report(app)
    warnings = str(app.startup_warnings)
    app.shutdown()
    assert "HIDDEN_" in warnings, "Otherwise this shows nothing"
    assert "HIDDEN" not in text
    assert "voice.wake.phrases (not shown)" in text  # What comes after it is hidden, too.


# Found when the repairs were checked again


def test_an_update_never_touches_a_foreign_folder(
    packages: dict[str, Path], home: Path, tmp_path: Path
) -> None:
    other = tmp_path / "web project"
    pages = [other / "app" / p for p in ("page.tsx", "versions/v1/page.tsx", "downloads/a.tsx")]
    for page in pages:
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text("mine")
    release = update.Release("99.0.0", 1, "0" * 64, "https://example.org/x.whl", "")
    with pytest.raises(install.InstallError, match="no SAM"):
        update.use_package(packages[NEW], other)
    with pytest.raises(install.InstallError, match="no SAM"):
        update.download(release, other, lambda *_a: pytest.fail("It must not even ask"))
    assert sorted(p for p in other.rglob("*") if p.is_file()) == sorted(pages)
    # Also next to SAM only what she made herself goes away.
    mine = [home / "app" / p for p in ("downloads/mine.txt", "versions/0.0.1/mine.txt")]
    for path in mine:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("mine")
    update.use_package(packages[NEW], home)
    install.uninstall(home, places=_places(tmp_path))
    assert all(path.read_text() == "mine" for path in mine)
    assert not (home / "app" / "versions" / NEW).exists()


def test_shortcuts_of_another_sam_stay_while_it_is_there(home: Path, tmp_path: Path) -> None:
    second = tmp_path / "second"
    shutil.copytree(home, second)
    places = _places(tmp_path)
    install.install(home, places=places)
    with pytest.raises(install.InstallError, match="another SAM"):
        install.install(second, places=places)
    assert install.status(home, places=places)["shortcuts"]["desktop"]
    install.uninstall(home, places=places)
    assert install.install(second, places=places)["shortcuts"]["desktop"]


def test_uninstalling_goes_on_if_a_file_is_in_use(home: Path, tmp_path: Path) -> None:
    places = _places(tmp_path)
    install.install(home, places=places)
    icon = home / "app" / "SAM.ico"
    with icon.open("rb"):
        done = install.uninstall(home, places=places)
    assert done["in_use"] == [str(icon)] and not (home / "app" / "launch.pyw").exists()


def test_the_command_file_works_in_a_folder_with_hindi_letters(
    packages: dict[str, Path], home: Path, tmp_path: Path
) -> None:
    update.use_package(packages[NEW], home)
    folder = tmp_path / "संजीव SAM & co"
    shutil.copytree(home, folder)
    command = (ROOT / "sam.cmd").read_text(encoding="utf-8")
    (folder / "sam.cmd").write_text(
        command.replace("%~dp0.venv\\Scripts\\python.exe", sys.executable), encoding="utf-8",
        newline="\r\n",
    )  # fmt: skip
    done = subprocess.run(  # noqa: S603
        f'cmd /d /c ""{folder / "sam.cmd"}" version"', capture_output=True, text=True,
        encoding="utf-8", timeout=60, check=False,
    )  # fmt: skip
    assert NEW in done.stdout, done.stdout + done.stderr


def test_a_new_version_that_cannot_even_start_is_left_from_the_terminal(
    packages: dict[str, Path], home: Path
) -> None:
    shutil.copytree(ROOT / "src" / "sam", home / "src" / "sam", dirs_exist_ok=True)
    update.use_package(packages[NEW], home)
    broken = home / "app" / "versions" / NEW / "sam" / "cli" / "main.py"
    broken.write_text("raise RuntimeError('broken')")

    def run(*words: str) -> subprocess.CompletedProcess[str]:
        starter = home / "app" / "launch.pyw"
        return subprocess.run(  # noqa: S603
            [sys.executable, str(starter), "--terminal", *words], cwd=home, capture_output=True,
            text=True, encoding="utf-8", timeout=60, check=False,
        )  # fmt: skip

    assert "broken" in run("app", "status").stderr
    assert launcher.read_state(home / "app")["tries"] == 0  # This opens no window.
    assert "broken" in run("app").stderr
    assert launcher.read_state(home / "app")["tries"] == 1
    done = run("app", "rollback")
    assert done.returncode == 0, done.stderr
    assert launcher.read_state(home / "app")["version"] == sam.__version__


def test_a_start_that_another_one_overtook_keeps_the_new_version(
    packages: dict[str, Path], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    update.use_package(packages[NEW], home)
    write = launcher.write_state

    def overtaken(app: Path, state: dict[str, Any]) -> None:
        write(app, state)  # The other start has done it.
        raise PermissionError("in use")

    monkeypatch.setattr(launcher, "write_state", overtaken)
    assert launcher.choose(home) == home / "app" / "versions" / NEW


def test_the_way_back_remembers_which_source_was_left(
    packages: dict[str, Path], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    update.use_package(packages[OLD], home)
    monkeypatch.setattr(sam, "__version__", OLD)
    (home / "src" / "sam" / "__init__.py").write_text('__version__ = "9.9.8.5"\n')
    launcher.write_state(home / "app", {"version": OLD, "chosen": "9.9.8"})
    (home / "src" / "sam" / "__init__.py").write_text('__version__ = "9.9.8"\n')
    update.use_package(packages[NEW], home)
    old = home / "app" / "versions" / OLD
    assert [launcher.choose(home) for _ in range(4)][2:] == [old, old]


def test_a_full_disk_does_not_spoil_the_end(
    packages: dict[str, Path], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    update.use_package(packages[NEW], home)
    monkeypatch.setattr(sam, "__version__", NEW)

    def full(*_a: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(update, "write_state", full)
    update.confirm_start(home)
    assert launcher.read_state(home / "app")["trial"]


def test_the_installer_repairs_a_half_unpacked_pip(home: Path) -> None:
    subprocess.run(  # noqa: S603
        [sys.executable, "-m", "venv", "--without-pip", str(home / ".venv")], check=True, timeout=60
    )
    packages_folder = home / ".venv" / "Lib" / "site-packages"
    (packages_folder / "pip").mkdir()
    (packages_folder / "pip" / "__init__.py").write_text('__version__ = "1"\n')
    (packages_folder / "mine.py").write_text("stays = True")
    text = (ROOT / "Install SAM.cmd").read_text(encoding="utf-8")
    text = re.sub(r"-m pip install .*? (\|\||&&)", r"-m pip --version \1", text)
    text = text.replace("-m sam app install", "-c pass")
    script = home / "Install SAM.cmd"
    script.write_text(text, encoding="utf-8", newline="\r\n")
    done = subprocess.run(  # noqa: S603
        ["cmd", "/c", str(script)], input="Y\nY\n\n", capture_output=True, text=True,  # noqa: S607
        timeout=120, check=False,
    )  # fmt: skip
    assert done.returncode == 0 and "SAM is installed" in done.stdout, done.stdout + done.stderr
    assert (packages_folder / "mine.py").is_file() and "Making SAM" not in done.stdout


def test_two_copies_of_the_settings_in_one_moment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sam.core import config

    file = tmp_path / "local_config.json"
    manager = config.ConfigManager(file, backups_dir=tmp_path / "copies")
    for number in range(20):
        file.write_text(str(number))
        manager.backup_existing()
    assert [p.read_text() for p in sorted((tmp_path / "copies").iterdir())] == [
        str(n) for n in range(20)
    ]
