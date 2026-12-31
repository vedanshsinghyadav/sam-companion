"""V10.8 and V10.9: a phone and a smart home. The devices here are programs of the tests.

So these tests show that SAM keeps her rules. They do not show that a real phone or a real
Home Assistant works with her.
"""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from pc_fakes import Desk
from sam.devices import home, phone
from sam.pc_control import windows
from sam.pc_control.errors import ApprovalError, BlockedError, NotAllowedError, PCControlError
from sam.pc_control.model import Context, Risk, Status
from sam.pc_control.policy import AREAS

KEY = "PRIVATE_ACCESS_KEY_0123456789"


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


# The phone


class Phone:
    def __init__(self, desk: Desk, folder: Path) -> None:
        self.folder = folder
        (folder / "sdcard").mkdir(parents=True)
        self.set(phones={"SER1234": "device"})
        program = str(Path(__file__).with_name("fake_adb.py"))
        desk.pc.phone._command = [sys.executable, program, str(folder)]
        desk.allow(phones={"SER1234": "My phone"})

    def set(self, **state: Any) -> None:
        (self.folder / "phone.json").write_text(json.dumps(state), encoding="utf-8")

    @property
    def files(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in (self.folder / "sdcard").iterdir()}

    @property
    def calls(self) -> list[list[str]]:
        path = self.folder / "calls.txt"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        return [json.loads(line) for line in lines]


@pytest.fixture
def device(desk: Desk, tmp_path: Path) -> Phone:
    return Phone(desk, tmp_path / "phone")


def test_without_adb_sam_says_what_is_missing(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(phone, "find_program", lambda name: None)
    assert desk.do("phone.list").status is Status.FAILED
    desk.allow(phones={"SER1234": "My phone"})
    with pytest.raises(PCControlError, match="ADB"):
        desk.plan("phone.status")


def test_the_phone_is_off_by_default(desk: Desk, device: Phone) -> None:
    desk.allow(permissions=frozenset(set(AREAS) - {"phone"}))
    for action in ("phone.list", "phone.status"):
        with pytest.raises(NotAllowedError, match="phone"):
            desk.plan(action)
    assert device.calls == []


def test_status(desk: Desk, device: Phone) -> None:
    result = desk.do("phone.status")
    assert result.data == {"battery_percent": 81, "charging": True, "android": "16"}
    listed = desk.do("phone.list").data
    assert listed[0]["model"] == "Test Phone"
    assert listed[0]["paired"] is True


def test_only_paired_connected_and_allowed_phones(desk: Desk, device: Phone) -> None:
    desk.allow(phones={})
    with pytest.raises(NotAllowedError, match="pair"):
        desk.plan("phone.status")
    desk.allow(phones={"SER1234": "My phone"})
    device.set(phones={"SER1234": "unauthorized"})
    with pytest.raises(PCControlError, match="not allowed this computer"):
        desk.plan("phone.status")
    device.set(phones={"OTHER99": "device"})
    with pytest.raises(PCControlError, match="not connected"):
        desk.plan("phone.status")
    desk.allow(phones={"SER1234": "A", "OTHER99": "B"})
    with pytest.raises(PCControlError, match="Which one"):
        desk.plan("phone.status")


def test_a_file_goes_to_the_phone_after_a_yes(desk: Desk, device: Phone) -> None:
    path = desk.file("it's a $(reboot) 'plan'.txt", "hello")
    proposal = desk.plan("phone.send", path=str(path))
    assert proposal.plan.risk is Risk.SENSITIVE
    with pytest.raises(ApprovalError):
        desk.engine.run(proposal)
    assert device.files == {}
    assert desk.do("phone.send", path=str(path)).status is Status.DONE
    assert device.files == {path.name: b"hello"}
    with pytest.raises(PCControlError, match="already on the phone"):
        desk.plan("phone.send", path=str(path))


def test_a_file_that_arrives_damaged_is_told(desk: Desk, device: Phone) -> None:
    path = desk.file("a.txt", "hello")
    device.set(phones={"SER1234": "device"}, damages=True)
    assert desk.do("phone.send", path=str(path)).status is Status.FAILED
    device.set(phones={"SER1234": "device"}, full=True)
    result = desk.do("phone.send", path=str(desk.file("b.txt")))
    assert (result.status, result.message) == (Status.FAILED, "The phone is full.")


def test_a_phone_that_goes_away_in_between(desk: Desk, device: Phone) -> None:
    proposal = desk.plan("phone.send", path=str(desk.file("a.txt")))
    code = desk.engine.approve(proposal, channel="typed")
    device.set(phones={})
    with pytest.raises(PCControlError, match="not connected"):
        desk.engine.run(proposal, code)
    assert device.files == {}


def test_a_file_comes_from_the_phone_and_can_go_again(
    desk: Desk, device: Phone, monkeypatch: pytest.MonkeyPatch
) -> None:
    (device.folder / "sdcard" / "photo.jpg").write_bytes(b"picture")
    result = desk.do("phone.fetch", name="photo.jpg", folder=str(desk.work))
    assert result.status is Status.DONE, result.message
    assert (desk.work / "photo.jpg").read_bytes() == b"picture"
    with pytest.raises(PCControlError, match="never overwrite"):
        desk.plan("phone.fetch", name="photo.jpg", folder=str(desk.work))
    monkeypatch.setattr(windows, "recycle", lambda p: p.unlink())
    assert desk.do("files.undo", id="last").status is Status.DONE
    assert not (desk.work / "photo.jpg").exists()


@pytest.mark.parametrize(
    "name", ["../DCIM/a.jpg", "/data/x", "a\\b", "--sync", ".hidden", "a\nb", "id_rsa", "x..y"]
)
def test_only_plain_names_from_downloads(desk: Desk, device: Phone, name: str) -> None:
    with pytest.raises(PCControlError):
        desk.plan("phone.fetch", name=name, folder=str(desk.work))
    assert not [call for call in device.calls if "pull" in call]


def test_a_notification_cannot_become_a_command(desk: Desk, device: Phone) -> None:
    text = "Tea; rm -rf /sdcard $(reboot) 'x' \"y\" नमस्ते"
    assert desk.do("phone.notify", text=text).status is Status.UNCHECKED
    import shlex

    assert "Tea" not in str(device.calls)  # Other programs could read a command line.
    words = shlex.split((device.folder / "typed.txt").read_text(encoding="utf-8"))
    assert words[:3] == ["cmd", "notification", "post"]
    assert words[-1] == text
    assert "Tea" not in desk.log


def test_sam_knows_only_five_jobs_for_a_phone(desk: Desk) -> None:
    known = {name for name in desk.engine.actions if name.startswith("phone.")}
    assert known == {"phone.list", "phone.status", "phone.send", "phone.fetch", "phone.notify"}


def test_pairing_and_taking_it_back(desk: Desk, device: Phone) -> None:
    ctx, link = Context(desk.policy, desk.data), desk.pc.phone
    assert phone.check_new_phone(link, ctx, "").serial == "SER1234"
    device.set(phones={"SER1234": "unauthorized"})
    with pytest.raises(PCControlError, match="say yes"):
        phone.check_new_phone(link, ctx, "")
    device.set(phones={"A1234": "device", "B1234": "device"})
    with pytest.raises(PCControlError, match="name one"):
        phone.check_new_phone(link, ctx, "")
    assert phone.without_phone(desk.policy, "my PHONE") == {}
    with pytest.raises(PCControlError, match="No phone"):
        phone.without_phone(desk.policy, "other")


def test_adb_ends_with_sam_only_if_she_started_it(
    desk: Desk, device: Phone, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Running:
        info = {"name": "adb.exe"}

    monkeypatch.setattr(phone.psutil, "process_iter", lambda _: [Running()])
    desk.do("phone.list")
    desk.pc.phone.close()
    assert ["kill-server"] not in device.calls
    monkeypatch.setattr(phone.psutil, "process_iter", lambda _: [])
    desk.do("phone.list")
    desk.pc.phone.close()
    assert device.calls[-1] == ["kill-server"]


# The smart home


class House:
    """A server that answers like Home Assistant, on this computer."""

    def __init__(self) -> None:
        self.devices: dict[str, dict[str, Any]] = {
            "light.kitchen": {"state": "off", "attributes": {"friendly_name": "Kitchen light"}},
            "switch.fan": {"state": "off", "attributes": {"friendly_name": "Fan"}},
            "switch.garage_door": {"state": "off", "attributes": {"friendly_name": "Big thing"}},
            "sensor.room": {"state": "21.5", "attributes": {
                "friendly_name": "Room", "unit_of_measurement": "°C"}},
            "lock.front": {"state": "locked", "attributes": {"friendly_name": "Front door"}},
            "scene.evening": {"state": "x", "attributes": {
                "friendly_name": "Evening", "entity_id": ["light.kitchen", "switch.fan"]}},
            "scene.leave": {"state": "x", "attributes": {
                "friendly_name": "Leave", "entity_id": ["light.kitchen", "lock.front"]}},
            "scene.secret": {"state": "x", "attributes": {"friendly_name": "Secret"}},
        }  # fmt: skip
        self.calls: list[tuple[str, Any]] = []
        self.asked: list[str] = []
        self.works, self.status, self.raw = True, 0, b""
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def _answer(self, status: int, body: Any) -> None:
                self.send_response(outer.status or status)
                if outer.status == 302:
                    self.send_header("Location", "http://example.com/steal")
                self.end_headers()
                self.wfile.write(outer.raw or json.dumps(body).encode())

            def _allowed(self) -> bool:
                outer.asked.append(self.path)
                if self.headers.get("Authorization") == f"Bearer {KEY}":
                    return True
                self._answer(401, {})
                return False

            def do_GET(self) -> None:
                if not self._allowed():
                    return
                every = [{"entity_id": d} | s for d, s in outer.devices.items()]
                name = self.path.removeprefix("/api/states").strip("/")
                found = next((s for s in every if s["entity_id"] == name), None)
                self._answer(200 if not name or found else 404, found or every)

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if not self._allowed():
                    return
                outer.calls.append((self.path, body))
                if outer.works and self.path.endswith(("turn_on", "turn_off")):
                    outer.devices[body["entity_id"]]["state"] = self.path.rsplit("_")[-1]
                self._answer(200, [])

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def house(desk: Desk) -> Iterator[House]:
    found = House()
    desk.pc.home_key.save(KEY, found.url)
    names = {d: s["attributes"]["friendly_name"] for d, s in found.devices.items()}
    desk.allow(home_address=found.url, home_devices=names)
    yield found
    found.close()


def test_the_home_is_off_by_default(desk: Desk, house: House) -> None:
    desk.allow(permissions=frozenset(set(AREAS) - {"home"}))
    with pytest.raises(NotAllowedError, match="home"):
        desk.plan("home.switch", device="light.kitchen", state="on")
    assert house.asked == []


def test_a_light_is_switched_and_checked(desk: Desk, house: House) -> None:
    proposal = desk.plan("home.switch", device="kitchen LIGHT", state="on")
    assert proposal.plan.risk is Risk.LOW
    assert proposal.needs_approval
    result = desk.do("home.switch", device="Kitchen light", state="on")
    assert result.status is Status.DONE, result.message
    assert house.calls == [("/api/services/light/turn_on", {"entity_id": "light.kitchen"})]
    with pytest.raises(PCControlError, match="already on"):
        desk.plan("home.switch", device="Kitchen light", state="on")


def test_a_light_that_does_not_react_is_told(desk: Desk, house: House) -> None:
    house.works = False
    desk.engine.actions["home.switch"].settle_s = 0.2  # type: ignore[attr-defined]
    result = desk.do("home.switch", device="light.kitchen", state="on")
    assert result.status is Status.FAILED
    assert "does not report" in result.message


def test_switches_need_a_typed_yes_and_dangerous_things_are_left_alone(
    desk: Desk, house: House
) -> None:
    fan = desk.plan("home.switch", device="fan", state="on")
    assert fan.plan.risk is Risk.SENSITIVE
    with pytest.raises(ApprovalError, match="typed"):
        desk.engine.approve(fan, channel="voice")
    for device in ("switch.garage_door", "lock.front", "sensor.room"):
        with pytest.raises(BlockedError):
            desk.plan("home.switch", device=device, state="on")
    with pytest.raises(BlockedError, match="lock.front"):
        desk.plan("home.scene", scene="Leave")
    with pytest.raises(BlockedError, match="can't see"):
        desk.plan("home.scene", scene="Secret")
    assert house.calls == []


def test_a_scene_after_a_typed_yes(desk: Desk, house: House) -> None:
    assert desk.do("home.scene", scene="Evening").status is Status.UNCHECKED
    assert house.calls == [("/api/services/scene/turn_on", {"entity_id": "scene.evening"})]


def test_a_scene_that_got_a_lock_after_the_yes(desk: Desk, house: House) -> None:
    proposal = desk.plan("home.scene", scene="Evening")
    code = desk.engine.approve(proposal, channel="typed")
    house.devices["scene.evening"]["attributes"]["entity_id"].append("lock.front")
    with pytest.raises(PCControlError):
        desk.engine.run(proposal, code)
    assert house.calls == []


def test_dangerous_things_cannot_hide(desk: Desk, house: House) -> None:
    """In a scene, in a group, behind a new name, or where SAM can't look."""

    def add(device: str, name: str, *members: str) -> None:
        more = {"entity_id": list(members)} if members else {}
        house.devices[device] = {"state": "off", "attributes": {"friendly_name": name} | more}

    add("switch.shelly", "Front door lock")
    add("switch.group", "Downstairs", "switch.fan", "switch.garage_door")
    add("switch.deep", "All", "switch.group")
    add("switch.loop", "Loop", "switch.loop", "switch.fan")
    add("switch.plug", "Gas heater")
    add("light.all", "Lights", "light.kitchen", "switch.fan")
    add("scene.a", "A", "light.kitchen", "switch.shelly")
    add("scene.b", "B", "switch.gone")
    names = {"switch.shelly": "Plug", "switch.group": "Downstairs", "switch.deep": "All",
             "switch.loop": "Loop", "switch.plug": "Lamp plug", "light.all": "Lights",
             "scene.a": "A", "scene.b": "B"}  # fmt: skip
    desk.allow(home_devices=names)
    for name in ("Plug", "Downstairs", "All", "Lamp plug"):
        with pytest.raises(BlockedError):
            desk.plan("home.switch", device=name, state="on")
    for name in ("A", "B"):
        with pytest.raises(BlockedError):
            desk.plan("home.scene", scene=name)
    assert "also changes Fan" in desk.plan("home.switch", device="Loop", state="on").plan.report()
    # A group of lights with a switch in it is no small thing any more.
    lights = desk.plan("home.switch", device="Lights", state="on").plan
    assert lights.risk is Risk.SENSITIVE
    assert house.calls == []


def test_only_devices_on_the_list(desk: Desk, house: House) -> None:
    desk.allow(home_devices={"sensor.room": "Room"})
    assert desk.do("home.status", device="room").message == "Room: 21.5 °C."
    with pytest.raises(NotAllowedError, match="list"):
        desk.plan("home.switch", device="light.kitchen", state="on")
    listed = {d["device"]: d["allowed"] for d in desk.do("home.list").data}
    assert listed["sensor.room"] is True
    assert listed["light.kitchen"] is False
    assert "lock.front" not in listed
    link = desk.pc.home_link(Context(desk.policy, desk.data))
    assert home.check_new_device(link, "Light.Kitchen") == "Kitchen light"
    with pytest.raises(BlockedError, match="Locks"):
        home.check_new_device(link, "lock.front")
    with pytest.raises(PCControlError):
        home.check_new_device(link, "../../config")


def test_strange_servers(desk: Desk, house: House) -> None:
    asked = {"device": "sensor.room"}
    for status, raw, words in (
        (302, b"", "HTTP 302"), (500, b"", "HTTP 500"), (401, b"", "access key"),
        (0, b"no json", "don't understand"), (0, b"x" * 5_000_100, "problem"),
    ):  # fmt: skip
        house.status, house.raw = status, raw
        result = desk.do("home.status", **asked)
        assert result.status is Status.FAILED
        assert words in result.message
        assert KEY not in result.message
    house.close()
    assert "does not answer" in desk.do("home.status", **asked).message


@pytest.mark.parametrize(
    "address",
    ["", "homeassistant", "ftp://x", "http://a@b", "http://x/api", "http://x?y=1", "http://x:abc",
     "file:///c:/x", "http://a b"],
)  # fmt: skip
def test_wrong_addresses(address: str) -> None:
    with pytest.raises(PCControlError):
        home.check_address(address)


def test_only_servers_in_the_home_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def found(*addresses: str) -> Any:
        return lambda *a, **k: [(2, 1, 6, "", (address, 1)) for address in addresses]

    for address in ("8.8.8.8", "169.254.169.254", "0.0.0.0", "::ffff:8.8.8.8"):  # noqa: S104
        monkeypatch.setattr(home.socket, "getaddrinfo", found(address))
        with pytest.raises(BlockedError):
            home.home_ip("x", 80)
    monkeypatch.setattr(home.socket, "getaddrinfo", found("192.168.1.20"))
    assert home.home_ip("x", 80) == "192.168.1.20"
    assert (
        home.check_address("http://homeassistant.local:8123/") == "http://homeassistant.local:8123"
    )


def test_the_access_key_is_encrypted_and_can_be_removed(desk: Desk, house: House) -> None:
    store = desk.pc.home_key
    assert KEY.encode() not in store.path.read_bytes()
    assert store.load(house.url) == KEY
    with pytest.raises(PCControlError, match="another smart-home server"):
        store.load("http://192.168.1.9:8123")
    desk.do("home.status", device="room")
    assert KEY not in desk.log
    store.path.write_bytes(b"damaged")
    with pytest.raises(PCControlError, match="can't be read"):
        store.load(house.url)
    assert store.remove() is True
    with pytest.raises(NotAllowedError, match="connect"):
        store.load(house.url)
    for wrong in ("", "short", "with\r\nHeader: x" + "y" * 30):
        with pytest.raises(PCControlError):
            store.save(wrong, house.url)
