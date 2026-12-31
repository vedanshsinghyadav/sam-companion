"""Lights, switches, sensors, and scenes of a Home Assistant server in the user's own network.

SAM searches no network. She knows only the one address that the user typed, and there only the
devices that the user allowed. Locks, alarms, doors, and everything else that could endanger
somebody are not in the list below, so she can't control them at all.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import re
import socket
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from sam.memory.crypto import WindowsDPAPIProtector, restrict_envelope_permissions
from sam.pc_control.errors import BlockedError, NotAllowedError, PCControlError
from sam.pc_control.model import Action, Check, Context, Done, Plan, Risk

DEVICE_RE = re.compile(r"[a-z_]{2,40}\.[a-z0-9_]{1,120}\Z")
SWITCHABLE = ("light", "switch")
READABLE = (*SWITCHABLE, "sensor", "binary_sensor", "scene")
_MAX_ANSWER = 5_000_000
_WAIT_S = 10.0
_MOST_MEMBERS = 40
_NAMES = "optional: part of the name"
# A switch or scene can be anything. These words tell of something that must not be a surprise.
_RISKY = re.compile(
    r"lock|alarm|siren|door|gate|garage|valve|gas|heater|heating|stove|oven|boiler|pump|"
    r"security|camera|smoke|medical|oxygen|geyser|iron|taala|darwaza|ताला|दरवाज़ा|दरवाजा|अलार्म",
    re.I,
)


class HomeLink(Protocol):
    """What SAM needs from a smart-home server. Others than Home Assistant can be added."""

    def states(self) -> list[dict[str, Any]]: ...

    def state(self, device: str) -> dict[str, Any]: ...

    def call(self, domain: str, service: str, device: str) -> None: ...


def check_address(url: str) -> str:
    """Accept only a server in the home network or on this computer."""
    text = url.strip().rstrip("/")
    try:
        parts = urlsplit(text)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        host, port, parts = "", None, urlsplit("")
    if (
        parts.scheme not in ("http", "https")
        or not re.fullmatch(r"[A-Za-z0-9.:-]{1,200}", host)
        or parts.username or parts.password or parts.path or parts.query or parts.fragment
    ):  # fmt: skip
        raise PCControlError("Please give an address such as http://homeassistant.local:8123")
    shown = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{shown}" + (f":{port}" if port else "")


def home_ip(host: str, port: int) -> str:
    """Resolve once and connect to exactly this address, so that a name can't lead elsewhere."""
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise PCControlError("I can't find the smart-home server.") from None
    addresses = [str(entry[4][0]) for entry in sorted(found, key=lambda e: e[0])]
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if (ip.is_private or ip.is_loopback) and not ip.is_unspecified and not ip.is_link_local:
            return address
    raise BlockedError("This server is not in your home network, so I don't talk to it.")


class _OtherServer(Exception):
    pass


class KeyStore:
    """The access key of the server, encrypted by Windows for this user account.

    The address of the server lies next to it, so that no other server ever gets the key.
    """

    def __init__(self, path: Path, protector: Any = None) -> None:
        self.path = path
        self._server = path.with_suffix(".server")
        self._protector = protector or WindowsDPAPIProtector(description="SAM smart home")

    def save(self, key: str, address: str) -> None:
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z0-9._~+/=-]{20,2000}", key):
            raise PCControlError("This does not look like an access key of Home Assistant.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.unlink(missing_ok=True)  # The old key must never stand next to a new address.
        self._server.write_text(address, encoding="utf-8")
        self.path.write_bytes(self._protector.protect(key.encode()))
        restrict_envelope_permissions(self.path)

    def load(self, address: str) -> str:
        try:
            # Keys from before version 1.1 have no address next to them.
            if self._server.is_file() and self._server.read_text(encoding="utf-8") != address:
                raise _OtherServer
            return str(self._protector.unprotect(self.path.read_bytes()).decode())
        except FileNotFoundError:
            raise NotAllowedError(
                "No smart home is connected. You can do that with: sam home connect ADDRESS"
            ) from None
        except _OtherServer:
            raise PCControlError(
                "The saved access key belongs to another smart-home server. Connect this one again."
            ) from None
        except Exception:  # Damaged, or from another account. The text could repeat parts of it.
            raise PCControlError("The saved access key can't be read. Connect again.") from None

    def remove(self) -> bool:
        there = self.path.is_file()
        self.path.unlink(missing_ok=True)
        self._server.unlink(missing_ok=True)
        return there


class HomeAssistantLink:
    """The official REST interface of Home Assistant. Proxies and redirects are never used."""

    def __init__(self, url: str, key: Callable[[], str]) -> None:
        self._parts = urlsplit(check_address(url))
        self._key = key

    def _ask(self, method: str, path: str, body: Any = None) -> Any:
        secure = self._parts.scheme == "https"
        host = self._parts.hostname or ""
        port = self._parts.port or (443 if secure else 80)
        address = home_ip(host, port)
        # With https the certificate must fit the name, so the name stays the target.
        connection = (
            http.client.HTTPSConnection(host, port, timeout=_WAIT_S) if secure
            else http.client.HTTPConnection(address, port, timeout=_WAIT_S)
        )  # fmt: skip
        headers = {
            "Host": self._parts.netloc, "Authorization": f"Bearer {self._key()}",
            "Content-Type": "application/json",
        }  # fmt: skip
        try:
            connection.request(
                method, path, None if body is None else json.dumps(body).encode(), headers
            )
            answer = connection.getresponse()
            content = answer.read(_MAX_ANSWER + 1)
        except (OSError, http.client.HTTPException, ValueError):
            raise PCControlError("The smart-home server does not answer.") from None
        finally:
            connection.close()
        if answer.status in (401, 403):
            raise NotAllowedError("The server refused the access key. Connect again.")
        if answer.status == 404:
            raise PCControlError("The server does not know this device.")
        if answer.status not in (200, 201) or len(content) > _MAX_ANSWER:
            raise PCControlError(f"The server reported a problem (HTTP {answer.status}).")
        try:
            return json.loads(content)
        except ValueError:
            raise PCControlError("The server gave an answer that I don't understand.") from None

    def states(self) -> list[dict[str, Any]]:
        found = self._ask("GET", "/api/states")
        return [s for s in found if isinstance(s, dict)] if isinstance(found, list) else []

    def state(self, device: str) -> dict[str, Any]:
        found = self._ask("GET", f"/api/states/{checked_id(device)}")
        return found if isinstance(found, dict) else {}

    def call(self, domain: str, service: str, device: str) -> None:
        body = {"entity_id": checked_id(device)}
        self._ask("POST", f"/api/services/{domain}/{service}", body)


def checked_id(device: str) -> str:
    if not DEVICE_RE.match(device):
        raise PCControlError("A device looks like light.kitchen")
    return device


def _name(state: Mapping[str, Any]) -> str:
    attributes = state.get("attributes")
    name = attributes.get("friendly_name") if isinstance(attributes, dict) else None
    name = " ".join(str(name or state.get("entity_id", "")).split())
    return "".join(c for c in name if c.isprintable())[:80]


def check_new_device(link: HomeLink, device: str) -> str:
    """Used by `sam home allow`. Returns the device's name, or refuses the dangerous ones."""
    device = checked_id(device.strip().casefold())
    if device.split(".")[0] not in READABLE:
        raise BlockedError(
            f"I only work with {', '.join(READABLE)}. Locks, alarms, and the like stay with you."
        )
    return _name(link.state(device))


def reached(link: HomeLink, device: str) -> dict[str, str]:
    """Everything that switching this device would change, with the names it has right now.

    Groups are followed to their members. Refuses if anything in it could be dangerous, or if SAM
    can't see what is in it.
    """
    found: dict[str, str] = {}
    waiting = [device]
    while waiting:
        one = waiting.pop()
        if one in found:
            continue
        if not DEVICE_RE.match(one) or one.split(".")[0] not in SWITCHABLE:
            raise BlockedError(f"It would change {one[:80]}, so I leave it to you.")
        if len(found) >= _MOST_MEMBERS:
            raise BlockedError("It would change too many devices at once, so I leave it to you.")
        try:
            state = link.state(one)
        except NotAllowedError:
            raise
        except PCControlError:
            raise BlockedError(f"I can't see what {one} is, so I don't switch it.") from None
        found[one] = name = _name(state)
        if _RISKY.search(f"{one} {name}") and not one.startswith("light."):
            raise BlockedError(
                f"{name or one} could be something that endangers people or the house, so I leave "
                "it to you."
            )
        attributes = state.get("attributes")
        members = attributes.get("entity_id") if isinstance(attributes, dict) else None
        if members is not None:
            waiting += [str(m) for m in (members if isinstance(members, list) else [members])]
    return found


class _HomeAction(Action):
    permission = "home"

    def __init__(self, link: Callable[[Context], HomeLink]) -> None:
        self.link = link

    def allowed(self, ctx: Context, name: str, domains: tuple[str, ...]) -> tuple[str, str]:
        """The one allowed device that is meant."""
        wanted = " ".join(name.casefold().split())
        devices = ctx.policy.home_devices
        hits = [(d, n) for d, n in devices.items() if wanted in (d, n.casefold())]
        if not hits:
            raise NotAllowedError(
                f"'{name[:60]}' is not on your list. You can add it with: sam home allow DEVICE"
            )
        if len(hits) > 1:
            raise PCControlError(f"Which one do you mean: {', '.join(d for d, _ in hits)}?")
        if hits[0][0].split(".")[0] not in domains:
            raise BlockedError(f"{hits[0][1]} can't be used like that.")
        return hits[0]


class ListDevices(_HomeAction):
    id = "home.list"
    about = "the devices that your smart-home server knows and that SAM could use"
    params = {"name": _NAMES}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        return self.plan(params, "List the smart-home devices", "your smart home")

    def execute(self, ctx: Context, plan: Plan) -> Done:
        part, data = plan.params.get("name", "").casefold().strip(), []
        for state in self.link(ctx).states():
            device = str(state.get("entity_id", ""))
            usable = DEVICE_RE.match(device) and device.split(".")[0] in READABLE
            if usable and part in f"{device} {_name(state)}".casefold():
                data.append({"device": device, "name": _name(state),
                             "allowed": device in ctx.policy.home_devices})  # fmt: skip
        return Done(f"I found {len(data)} devices that I could use.", data[:500])


class DeviceStatus(_HomeAction):
    id = "home.status"
    about = "what an allowed light, switch, or sensor reports"
    params = {"device": "its name, or its id such as light.kitchen"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        device, _ = self.allowed(ctx, params["device"], READABLE)
        return self.plan(params, "Ask a smart-home device", device)

    def execute(self, ctx: Context, plan: Plan) -> Done:
        device, name = self.allowed(ctx, plan.params["device"], READABLE)
        state = self.link(ctx).state(device)
        attributes = state.get("attributes")
        unit = attributes.get("unit_of_measurement") if isinstance(attributes, dict) else ""
        value = " ".join(f"{state.get('state', 'unknown')} {unit or ''}".split())[:80]
        return Done(f"{name}: {value}.", {"device": device, "state": value})


class SwitchDevice(_HomeAction):
    id = "home.switch"
    about = "turn an allowed light or switch on or off"
    params = {"device": "its name, or its id such as light.kitchen", "state": "on or off"}
    settle_s = 5.0

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        device, name = self.allowed(ctx, params["device"], SWITCHABLE)
        wanted = params["state"].strip().casefold()
        if wanted not in ("on", "off"):
            raise PCControlError("'state' must be on or off.")
        now = str(self.link(ctx).state(device).get("state", ""))
        if now == wanted:
            raise PCControlError(f"{name} is already {wanted}.")
        if now not in ("on", "off"):
            raise PCControlError(f"{name} does not answer right now.")
        is_light = device.startswith("light.")
        if _RISKY.search(name) and not is_light:
            raise BlockedError(
                f"{name} could be something that endangers people or the house, so I leave it "
                "to you."
            )
        changed = reached(self.link(ctx), device)
        is_light = all(one.startswith("light.") for one in changed)
        others = [f"also changes {n} ({d})" for d, n in sorted(changed.items()) if d != device]
        if changed[device].casefold() not in (name.casefold(), device):
            others.insert(0, f"the server calls it {changed[device]}")
        return self.plan(
            params, f"Turn {name} {wanted}", device, Risk.LOW if is_light else Risk.SENSITIVE,
            changes=(f"{name}: {now} -> {wanted}", *others),
            state=[device, now, wanted, changed],
            undo=f"turn it {now} again",
            warnings=() if is_light else ("I don't know what is connected to this switch.",),
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        device, _, wanted, _ = plan.state
        self.link(ctx).call(device.split(".")[0], f"turn_{wanted}", device)
        return Done(f"{plan.description.removeprefix('Turn ')}: done.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        device, _, wanted, _ = plan.state
        end = time.monotonic() + self.settle_s
        while True:
            if self.link(ctx).state(device).get("state") == wanted:
                return Check(True, "the device reports the new state")
            if time.monotonic() > end:
                return Check(False, "The device does not report the change.")
            time.sleep(0.3)


class StartScene(_HomeAction):
    id = "home.scene"
    about = "start an allowed scene; refused if it contains a lock, alarm, or the like"
    params = {"scene": "its name, or its id such as scene.evening"}

    def scan(self, ctx: Context, params: Mapping[str, str]) -> Plan:
        scene, name = self.allowed(ctx, params["scene"], ("scene",))
        attributes = self.link(ctx).state(scene).get("attributes")
        members = attributes.get("entity_id") if isinstance(attributes, dict) else None
        if not isinstance(members, list) or not members:
            raise BlockedError(f"I can't see what is in {name}, so I don't start it.")
        changed: dict[str, str] = {}
        for member in members:
            changed |= reached(self.link(ctx), str(member)[:160])
        return self.plan(
            params, f"Start the scene {name}", scene, Risk.SENSITIVE,
            changes=tuple(f"may change {n} ({d})" for d, n in sorted(changed.items())),
            state=[scene, changed],
            warnings=("I can't undo a scene.",),
        )  # fmt: skip

    def execute(self, ctx: Context, plan: Plan) -> Done:
        self.link(ctx).call("scene", "turn_on", plan.state[0])
        return Done(f"I started {plan.description.removeprefix('Start the scene ')}.")

    def verify(self, ctx: Context, plan: Plan, done: Done) -> Check:
        return Check(None, "the server took it; a scene reports no result")


ACTIONS = (ListDevices, DeviceStatus, SwitchDevice, StartScene)
