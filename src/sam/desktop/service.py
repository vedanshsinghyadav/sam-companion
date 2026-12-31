"""Everything the window can do, without any window code.

Slow work runs in a few named threads, one job at a time per name. Results come back through
one queue that the window empties, so no other thread ever touches the window.
"""

from __future__ import annotations

import copy
import logging
import queue
import re
import threading
import time
import zipfile
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

from sam.avatar.expressions import AvatarState
from sam.conversation.errors import ConversationError
from sam.conversation.recall import is_secret
from sam.core.app import SamApp
from sam.core.config import DEFAULT_CONFIG
from sam.core.errors import ConfigError, SamError
from sam.memory.manager import MemoryManager
from sam.memory.models import MemoryPayload, MemoryRecord
from sam.memory.wipe import remove_update_copies, update_copies
from sam.monitoring.models import ModelManager
from sam.pc_control.model import Context
from sam.pc_control.policy import ACCESS, check_folder, check_site
from sam.settings import Change, SettingsEngine
from sam.settings.engine import allowed_again, get
from sam.voice.activation import MICROPHONE_STATES, ActivationState
from sam.voice.errors import VoiceError
from sam.voice.interfaces import SpokenAnswer, Transcript
from sam.voice.phrases import phrases_from_config, set_phrase_enabled
from sam.voice.standby import StandbySession

if TYPE_CHECKING:
    from sam.devices.home import KeyStore
    from sam.pc_control.control import PCControl

logger = logging.getLogger("sam.desktop")

TEST_SENTENCE = "Hi, main Samriddhi hoon. Meri awaaz aapko kaisi lagi?"
# Messages for the terminal name a command. Here they name the page that does the same.
_COMMANDS = re.compile(
    r"(?P<way>\bwith: |: )?\bsam (?:"
    r"(?P<memory>memory (?:init|status|wipe|restore-rollback))"
    r'|(?P<pc>pc (?:on|off|actions|(?:allow|forbid) \w+|folder add(?: "PATH" --access \w+)?'
    r'|(?:app|site) add (?:"[^"\n]*"|\S+))|home (?:connect ADDRESS|allow DEVICE)|phone pair)'
    r"|(?P<voice>voice (?:wake (?:on|list)|devices))|(?P<modules>modules --enable \w+)"
    r"|(?P<avatar>avatar status)|(?P<models>chat status)|(?P<chat>chat\b(?! status))"
    r"|(?P<system>config --reset))"
)
_PAGES = {"memory": "Memory", "pc": "Permissions", "voice": "Voice", "modules": "Features",
          "avatar": "Avatar", "models": "AI models", "chat": "Chat",
          "system": "System"}  # fmt: skip
_UNDO = re.compile(r"with: sam pc do files\.undo id=\S+")
_ONLY_TYPED = re.compile(r": sam pc do (\S+)(?: \S+=\S+)*")
_VOICE_NAMES = {"hf": "Hindi", "af": "American English", "bf": "British English"}
_MEMORY_CHECK_S = 30.0
_CLOSE_WAIT_S = 10.0


@dataclass(frozen=True, slots=True)
class Event:
    """Something the window should show. `kind` says what `text` and `data` are."""

    kind: str
    text: str = field(default="", repr=False)
    data: Any = field(default=None, repr=False)


Done = Callable[[Any, BaseException | None], None]


class SamService:
    """SAM as the window sees her."""

    def __init__(self, root: Path) -> None:
        self.app = SamApp(root=root)
        self.settings = SettingsEngine(
            self.app.config_manager, self.app.paths.data_dir / "settings.lock"
        )
        self.models = ModelManager(self.app)
        self.events: queue.SimpleQueue[Event] = queue.SimpleQueue()
        self.listening_state = ActivationState.DISABLED
        self._lanes: dict[str, queue.SimpleQueue[Any]] = {}
        self._threads: list[threading.Thread] = []
        self._standby: StandbySession | None = None
        self._standby_thread: threading.Thread | None = None
        # Counts how often the user ended listening, so that no change of a setting undoes it.
        self._ended = 0
        self._listen_lock = threading.RLock()
        self._opened = False
        self._new_home_key: tuple[str, str] | None = None
        self._stop_wanted = False
        self._answering = False
        self._closing = False
        self._saved_at = 0.0
        self._memory_checked = time.monotonic()
        self._sights: set[str] = set()

    def tell(self, kind: str, text: str = "", data: Any = None) -> None:
        self.events.put(Event(kind, for_window(text), data))

    # Work in the background

    def do(self, lane: str, work: Callable[[], Any], done: Done | None = None) -> None:
        """Run `work` after earlier jobs of the same lane. `done` runs in the window's thread."""
        if self._closing:
            return
        if lane not in self._lanes:
            jobs: queue.SimpleQueue[Any] = queue.SimpleQueue()
            self._lanes[lane] = jobs
            thread = threading.Thread(
                target=self._work, args=(jobs,), name=f"sam-desktop-{lane}", daemon=True
            )
            self._threads.append(thread)
            thread.start()
        self._lanes[lane].put((work, done))

    def _work(self, jobs: queue.SimpleQueue[Any]) -> None:
        while (job := jobs.get()) is not None:
            work, done = job
            result, error = None, None
            try:
                result = work()
            except Exception as exc:  # Shown by the window; one bad job must not end the lane.
                error = exc
                if not isinstance(exc, SamError):
                    logger.warning("A task of the window failed (%s).", type(exc).__name__)
            if done is not None:
                self.events.put(Event("done", data=(done, result, error)))
            elif error is not None:
                self.tell("problem", explain(error))

    # Start and end

    def open(self) -> dict[str, Any]:
        """Start SAM. Loads no model and opens no device."""
        health = self.app.start()
        self.app.sight_listener = self._sees
        self._saved_at = self._config_time()
        self._opened = True
        return health

    def close(self) -> None:
        """Turn the microphone off, end every job, and free everything SAM uses."""
        self._closing = True
        if self._opened:  # Before that there is nothing to stop, and no part to ask for it.
            self.stop_answer()
            self.stop_listening()
            if (voice := self.app.voice_manager) is not None:
                voice.stop_speaking()
        for jobs in self._lanes.values():
            jobs.put(None)
        limit = time.monotonic() + _CLOSE_WAIT_S
        for thread in self._threads:
            thread.join(max(0.0, limit - time.monotonic()))
        self.app.shutdown()

    def _sees(self, what: str, on: bool) -> None:
        (self._sights.add if on else self._sights.discard)(what)
        self.tell("sight", ", ".join(sorted(self._sights)))

    # Settings

    def _config_time(self) -> float:
        try:
            return self.app.config_manager.local_config_path.stat().st_mtime
        except OSError:
            return 0.0

    def change(self, changes: Mapping[str, Any], *, confirmed: Iterable[str] = ()) -> Change:
        """Save settings and let SAM follow them at once."""
        return self._follow(lambda: self.settings.change(changes, confirmed=confirmed))

    def reset(self, *paths: str, confirmed: Iterable[str] = ()) -> Change:
        return self._follow(lambda: self.settings.reset(*paths, confirmed=confirmed))

    def import_settings(self, source: Path, *, confirmed: Iterable[str] = ()) -> Change:
        return self._follow(lambda: self.settings.import_file(source, confirmed=confirmed))

    def restore_settings(self, backup: Path, *, confirmed: Iterable[str] = ()) -> Change:
        return self._follow(lambda: self.settings.restore(backup, confirmed=confirmed))

    def _follow(self, save: Callable[[], Change]) -> Change:
        self._keep_avatar_place()
        before = get(self.app.config, "pc.home.address", "")
        change = save()
        self._keep_home_key(before, str(get(change.config, "pc.home.address", "")))
        self._apply(change.config)
        return change

    def _key_store(self) -> KeyStore:
        from sam.devices.home import KeyStore

        return KeyStore(self.app.paths.data_dir / "home" / "key.bin")

    def _keep_home_key(self, before: str, address: str) -> None:
        """The access key follows the saved server: a new one is kept, one without a server goes."""
        store, new = self._key_store(), self._new_home_key
        if not address:
            store.remove()
        elif new is not None and new[0] == address:
            store.save(new[1], address)
        elif before == address:
            return  # Something else was saved. The new server may still get its yes.
        if address or before:
            self._new_home_key = None

    def _apply(self, config: dict[str, Any]) -> None:
        self._saved_at = self._config_time()
        if config == self.app.config:
            return
        spoken = [c.get("voice") for c in (config, self.app.config)]
        talk = [get(c, "conversation", {}) for c in (config, self.app.config)]
        keys = ("follow_up_seconds", "barge_in")
        restart = (
            spoken[0] != spoken[1]
            or any(talk[0].get(k) != talk[1].get(k) for k in keys)
            or get(config, "modes.resource_mode") != get(self.app.config, "modes.resource_mode")
            or not get(config, "modules.voice.enabled", True)
        )
        with self._listen_lock:
            was_listening, ended = self.is_listening, self._ended
            muted = self._standby is not None and self._standby.muted
            if restart and was_listening:
                self._end_standby()  # It holds the old microphone, voice, and wake words.
        for problem in self.app.follow_config(config):
            self.tell("problem", problem)
        may = get(config, "voice.wake.enabled") and get(config, "modules.voice.enabled", True)
        with self._listen_lock:
            # Not if the user pressed Stop meanwhile. The lock keeps both in order.
            if restart and was_listening and may and self._ended == ended:
                self.start_listening(muted=muted)
        self.tell("settings")

    def _keep_avatar_place(self) -> None:
        """Remember where the user dragged the avatar before its settings are read again."""
        avatar = self.app.avatar
        if avatar is None or not avatar.is_open:
            return
        place = avatar.placement
        old = get(self.app.config, "avatar", {})
        moved = {
            "avatar.size": place.height,
            "avatar.position": None if place.position is None else list(place.position),
            "avatar.always_on_top": place.always_on_top,
        }
        moved = {k: v for k, v in moved.items() if old.get(k.split(".")[1]) != v}
        if moved:
            with suppress(ConfigError):  # A damaged file must not stop the reset that repairs it.
                saved = self.settings.change(moved).config
                # Only this part: what else is new in the file is still to be followed.
                self.app.config = self.app.config | {"avatar": saved["avatar"]}

    def settings_changed(self) -> bool:
        """Whether somebody else saved the settings file. Costs one look at the file."""
        return self._opened and self._config_time() != self._saved_at

    def reload_if_changed(self) -> bool:
        """Follow settings that another SAM window or a text editor saved meanwhile."""
        if self._config_time() == self._saved_at:
            return False
        loaded = self.app.config_manager.load(recover=True)
        if loaded.recovered:
            self._saved_at = self._config_time()
            self.tell("problem", "The settings file is damaged. SAM goes on with the old ones.")
            return False
        self._apply(loaded.config)
        return True

    # Chat

    @property
    def is_answering(self) -> bool:
        return self._answering

    def send(self, text: str) -> None:
        """Answer typed text. Pieces arrive as `piece` events, then one `answered`."""
        self._answering, self._stop_wanted = True, False
        self.do("chat", lambda: self._answer(text))

    def _answer(self, text: str) -> None:
        app = self.app
        problem = ""
        session = app.talk_session()
        try:
            engine = app.conversation
            if engine is None or session is None:
                raise ConversationError("Conversation is turned off. Turn it on under Features.")
            with engine.ask(session, text) as reply:
                if self._stop_wanted:  # Pressed while the model was still being prepared.
                    reply.cancel()
                app.show_mood(session, AvatarState.THINKING)
                first = True
                for piece in reply:
                    if first:
                        app.show_mood(session, AvatarState.SPEAKING)
                        first = False
                    self.tell("piece", piece)
        except SamError as exc:
            problem = str(exc)
        except Exception as exc:
            logger.warning("An answer failed (%s).", type(exc).__name__)
            problem = f"Something went wrong ({type(exc).__name__})."
        finally:
            self._answering = False
            if app.avatar is not None:
                app.avatar.show_state(AvatarState.IDLE)
            waits = session is not None and session.waits_for_yes
            self.tell("answered", problem, waits)

    def stop_answer(self) -> None:
        self._stop_wanted = True
        if self.app.conversation is not None:
            self.app.conversation.stop_answer()

    def new_conversation(self) -> None:
        self.stop_answer()
        session = self.app.talk_session()
        if session is not None:
            self.do("chat", session.clear)
        self.tell("fresh")  # What was said before this belongs to the old conversation.

    def prepare_model(self) -> None:
        """The user is about to type, so the model may begin to load."""
        low = get(self.app.config, "modes.resource_mode") == "low_resource"
        if self.app.conversation is not None and not low:
            self.app.conversation.prepare()

    # Listening

    @property
    def is_listening(self) -> bool:
        return self._standby_thread is not None and self._standby_thread.is_alive()

    @property
    def microphone_on(self) -> bool:
        voice = self.app.voice_manager if self._opened else None  # Its parts come one by one.
        return voice is not None and voice.microphone.is_recording

    def start_listening(self, *, muted: bool = False) -> None:
        """Wait for the wake word. The user pressed a button or chose it for every start."""
        with self._listen_lock:
            if not self.is_listening and not self._closing:
                self._start_standby(muted)

    def _start_standby(self, muted: bool) -> None:
        session = self.app.create_standby(
            reply=self._reply, on_change=self._voice_state,
            on_problem=lambda text: self.tell("problem", text),
        )  # fmt: skip
        if muted:
            session.mute()

        def run() -> None:
            try:
                session.run()
            except SamError as exc:
                self.tell("problem", str(exc))
            except Exception as exc:
                logger.warning("Standby ended (%s).", type(exc).__name__)
                self.tell("problem", f"Listening ended because of a fault ({type(exc).__name__}).")
            finally:
                self._voice_state(ActivationState.DISABLED)

        self._standby = session
        self._standby_thread = threading.Thread(target=run, name="sam-voice-standby", daemon=True)
        self._standby_thread.start()

    def _voice_state(self, state: ActivationState) -> None:
        self.listening_state = state
        self.tell("voice", state.value, state in MICROPHONE_STATES)

    def _reply(self, heard: Transcript) -> str | SpokenAnswer:
        self.tell("heard", heard.text)
        return self.app.reply_to_voice(
            heard,
            on_sentence=lambda line: self.tell("said", line),
            on_problem=lambda text: self.tell("problem", text),
        )

    def toggle_mute(self) -> None:
        if self._standby is not None:
            self._standby.unmute() if self._standby.muted else self._standby.mute()

    def stop_listening(self) -> None:
        """Close the microphone. It is off when this returns, and stays off."""
        self._ended += 1
        with self._listen_lock:
            self._end_standby()

    def _end_standby(self) -> None:
        session, self._standby = self._standby, None
        if session is not None:
            session.stop()
        thread = self._standby_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(_CLOSE_WAIT_S)

    def test_voice(self) -> None:
        voice = self.app.voice_manager
        if voice is None:
            raise VoiceError("Voice is turned off. Turn it on under Features.")
        try:
            voice.speak(TEST_SENTENCE)
        finally:
            if not self.is_listening:
                voice.release_models()

    def stop_voice(self) -> None:
        if self.app.voice_manager is not None:
            self.app.voice_manager.stop_speaking()

    def wake_phrases(self) -> list[dict[str, Any]]:
        return list(self.app.wake_status()["phrases"])

    def renew_devices(self) -> None:
        """Let the sound library look for devices again. It does that only when it starts."""
        from sam.voice.audio import find_devices_again

        voice = self.app.voice_manager
        if self.is_listening or (voice is not None and voice.state != "idle"):
            raise VoiceError("Please stop listening first. Then SAM can look for devices again.")
        find_devices_again()

    def voices(self) -> list[tuple[tuple[str, str], str]]:
        """SAM's voices on this computer as ((backend, voice), name). Only female ones."""
        folder = self.app.paths.data_dir / "models" / "voice" / "tts"
        found = []
        try:
            with zipfile.ZipFile(folder / "kokoro" / "voices-v1.0.bin") as file:
                names = sorted(Path(n).stem for n in file.namelist())
        except (OSError, zipfile.BadZipFile):
            names = []
        order = list(_VOICE_NAMES)
        for name in sorted(names, key=lambda n: order.index(n[:2]) if n[:2] in order else 9):
            if name[:2] in _VOICE_NAMES:
                title = name[3:].replace("_", " ").title()
                found.append((("kokoro", name), f"{title}, {_VOICE_NAMES[name[:2]]}"))
        for model in sorted((folder / "piper").glob("*.onnx")):
            title = model.stem.split("-")[1:2] or [model.stem]
            found.append((("piper", model.stem), f"{title[0].title()}, {model.stem[:2]} (Piper)"))
        return found

    def hearing_models(self) -> list[tuple[str, str]]:
        """The speech recognition models on this computer."""
        folder = self.app.paths.data_dir / "models" / "voice" / "stt"
        names = [p.name.removeprefix("faster-whisper-") for p in folder.glob("faster-whisper-*")]
        return [(name, name.replace("-", " ").capitalize()) for name in sorted(names)]

    def chat_models(self) -> list[tuple[str, str]]:
        """Models for conversations on this computer, also ones that the user added."""
        folder = self.app.paths.data_dir / "models" / "chat"
        return [(p.stem, p.stem) for p in sorted(folder.glob("*.gguf")) if ".mmproj" not in p.name]

    def set_wake_phrase(self, phrase_id: str, on: bool) -> Change:
        saved = get(self.app.config, "voice.wake.phrases", {})
        changed = set_phrase_enabled(saved, phrase_id, on)
        if not any(p.enabled for p in phrases_from_config(changed)):
            raise VoiceError("At least one wake word must stay on.")
        return self.change({"voice.wake.phrases": changed})

    # Avatar

    def show_avatar(self) -> None:
        """Bring the avatar back, or put it away. The setting is not changed."""
        if problem := self.app.toggle_avatar():
            self.tell("problem", problem)

    # Memory. Opening the store unlocks it with the Windows account of the user.

    def _memory(self) -> MemoryManager:
        manager = self.app.memory_manager
        if manager is None or not self.app.registry.get("memory").enabled:
            raise SamError("Memory is turned off. Turn it on under Features.")
        return manager

    def memory_state(self) -> str:
        """`off`, `incognito`, `not_set_up`, `needs_help`, `incomplete`, or `ready`.

        Unlocks nothing.
        """
        try:
            manager = self._memory()
        except SamError:
            return "off"
        if manager.incognito:
            return "incognito"
        found = manager.inspect_status(verify=False)["recovery_artifacts"]
        if found["recovery_required"]:
            unfinished = any(value for key, value in found.items() if key != "recovery_required")
            return "needs_help" if unfinished else "incomplete"
        return "ready" if manager.envelope_path.is_file() else "not_set_up"

    def set_up_memory(self) -> None:
        """Create the encrypted store. Called only for the user's button."""
        if self.memory_state() != "not_set_up":
            raise SamError("Memory is already set up or cannot be set up now.")
        current = self._memory()
        new = MemoryManager(
            current.base_dir, allow_init=True,
            allow_short_term_persistence=current.allow_short_term_persistence,
            vector_dim=int(get(self.app.config, "memory.vector_dim", 256)),
        )  # fmt: skip
        new.open()
        new.close()

    def notes(self) -> tuple[list[MemoryRecord], int]:
        """All saved notes, newest first, and how many could not be read."""
        manager = self._memory()
        records = manager.list_active(limit=1000)
        unreadable = len(manager.last_unreadable_ids)
        return sorted(records, key=lambda r: r.updated_at, reverse=True), unreadable

    def edit_note(self, note: MemoryRecord, text: str) -> None:
        """Keep a corrected text. Encryption and checks are those of the store."""
        _refuse_secrets(text)
        summary = note.payload.summary if text == note.payload.text else ""
        self._memory().update(note.memory_id, replace(note.payload, text=text, summary=summary))

    def add_note(self, text: str) -> None:
        """Save what the user typed into the memory page and asked to keep."""
        _refuse_secrets(text)
        self._memory().create(MemoryPayload(text=text), tier="long_term", user_approved=True)

    def delete_all_notes(self, phrase: str) -> None:
        """Delete the whole memory. The user types the exact words that the store asks for."""
        self._memory().wipe(confirmation=phrase)
        remove_update_copies(self.app.paths.backups_dir)

    def has_update_copies(self) -> bool:
        """Whether SAM keeps copies of the notes from before an update."""
        return bool(update_copies(self.app.paths.backups_dir))

    def delete_note(self, memory_id: str) -> None:
        result = self._memory().delete(memory_id)
        if result.status != "deleted":
            raise SamError("The note is not fully deleted yet. Please try again.")

    def export_notes(self, target: Path) -> int:
        """Write all notes as plain text. The window has asked for exactly that."""
        done = self._memory().export_memories(target, confirm_plaintext=True, overwrite=True)
        return int(done["record_count"])

    # Permissions

    def with_folder(self, path: str, access: str) -> dict[str, Any]:
        """The change that allows a folder. Protected and too wide ones are refused."""
        if access not in ACCESS:
            raise SamError("Unknown kind of access.")
        folder = str(check_folder(path, self.app.protected))
        kept = [f for f in self._listed("folders") if f["path"].casefold() != folder.casefold()]
        return {"pc.folders": [*kept, {"path": folder, "access": access}]}

    def without_folder(self, path: str) -> dict[str, Any]:
        return {"pc.folders": [f for f in self._listed("folders") if f["path"] != path]}

    def with_name(self, kind: str, name: str) -> dict[str, Any]:
        """The change that allows an app (`apps`) or a website (`sites`)."""
        if kind == "sites":
            name = check_site(name)
        else:
            pc = self.app.pc_control
            if pc is None:
                raise SamError("PC control is turned off. Turn it on under Features.")
            name = pc.catalog.find(name).name
        kept = [n for n in self._listed(kind) if n.casefold() != name.casefold()]
        return {f"pc.{kind}": [*kept, name]}

    def without_name(self, kind: str, name: str) -> dict[str, Any]:
        return {f"pc.{kind}": [n for n in self._listed(kind) if n != name]}

    def _listed(self, kind: str) -> list[Any]:
        return list(get(self.app.config, f"pc.{kind}", []))

    # Own devices. Each one is connected only for the user's button.

    def _pc(self, area: str) -> tuple[PCControl, Context]:
        policy = self.app.pc_policy()
        policy.require(area)
        pc = self.app.pc_control
        if pc is None:
            raise SamError("PC control is turned off. Turn it on under Features.")
        return pc, Context(policy, self.app.paths.data_dir / "pc")

    def new_phone(self) -> dict[str, Any]:
        """The change that pairs the one phone that is connected and said yes itself."""
        from sam.devices.phone import check_new_phone

        pc, context = self._pc("phone")
        found = check_new_phone(pc.phone, context, "")
        name = " ".join((found.model or "my phone").split())[:60]
        others = {n.casefold() for s, n in context.policy.phones.items() if s != found.serial}
        number, base = 2, name
        while name.casefold() in others:
            name, number = f"{base} {number}", number + 1
        return {"pc.phones": dict(context.policy.phones) | {found.serial: name}}

    def without_phone(self, serial: str) -> dict[str, Any]:
        phones = get(self.app.config, "pc.phones", {})
        return {"pc.phones": {s: n for s, n in phones.items() if s != serial}}

    def connect_home(self, address: str, key: str) -> dict[str, Any]:
        """Try the smart-home server and return the change. Its key is kept once that is saved."""
        from sam.devices.home import HomeAssistantLink, check_address

        _, context = self._pc("home")
        address = check_address(address)
        HomeAssistantLink(address, key.strip).states()  # Fails here if one of them is wrong.
        self._new_home_key = (address, key)
        same = address == context.policy.home_address
        devices = dict(context.policy.home_devices) if same else {}
        return {"pc.home": {"address": address, "devices": devices}}

    def disconnect_home(self) -> dict[str, Any]:
        """The change that forgets the server and its devices. The access key goes with it."""
        return {"pc.home": {"address": "", "devices": {}}}

    def home_choices(self) -> list[tuple[str, str]]:
        """Devices of the smart home that SAM can work with and that are not allowed yet."""
        from sam.devices.home import READABLE

        pc, context = self._pc("home")
        found = []
        for state in pc.home_link(context).states():
            device = str(state.get("entity_id", ""))
            if device.split(".")[0] in READABLE and device not in context.policy.home_devices:
                found.append((device, str(state.get("attributes", {}).get("friendly_name", ""))))
        return sorted(found)

    def with_device(self, device: str) -> dict[str, Any]:
        from sam.devices.home import check_new_device

        pc, context = self._pc("home")
        name = check_new_device(pc.home_link(context), device)
        devices = dict(context.policy.home_devices) | {device: name}
        return {"pc.home": {"address": context.policy.home_address, "devices": devices}}

    def without_device(self, device: str) -> dict[str, Any]:
        home = get(self.app.config, "pc.home", {})
        kept = {d: n for d, n in home.get("devices", {}).items() if d != device}
        return {"pc.home": {"address": home.get("address", ""), "devices": kept}}

    def forbid_everything(self) -> Change:
        """Take every PC permission back at once and forget a smart-home key. Never asks."""
        if (pc := self.app.pc_control) is not None:
            pc.engine.revoke_all()
        # From the file, because it may have become stricter a moment ago.
        saved = self.app.config_manager.load(recover=True).config
        now, nothing = saved["pc"], copy.deepcopy(DEFAULT_CONFIG["pc"])
        self._new_home_key = None
        for area, usual in nothing["permissions"].items():
            nothing["permissions"][area] = usual and now.get("permissions", {}).get(area) is True
        # The user's own choices stay where they are more careful than usual.
        if now.get("confirm") == "everything":
            nothing["confirm"] = "everything"
        nothing["approval_seconds"] = min(nothing["approval_seconds"], now["approval_seconds"])
        try:
            return self.change({"pc": nothing})
        finally:
            self._key_store().remove()  # Also if the settings cannot be saved.

    def history(self, limit: int = 100) -> tuple[list[dict[str, Any]], str | None]:
        """What SAM did on the PC, newest first, and whether the log was tampered with."""
        pc = self.app.pc_control
        if pc is None:
            return [], None
        audit = pc.engine.audit
        return list(reversed(audit.entries(limit))), audit.problem()

    # Modules

    def modules(self) -> list[dict[str, Any]]:
        """Every module, what it needs, and why it does not work, if so."""
        needed_by = self.app.registry.get_dependents
        return [
            dict(item) | {"needed_by": needed_by(str(item["module_id"]), enabled_only=True)}
            for item in self.app.registry.list_modules()
        ]

    def switch_module(
        self, module_id: str, on: bool, *, confirmed: Iterable[str] = ()
    ) -> Change:
        """Switch one module. Refused if another one that is on needs it."""
        record = self.app.registry.get(module_id)
        users = self.app.registry.get_dependents(module_id, enabled_only=True)
        if not on and users:
            raise SamError(f"{record.name} is needed by: {', '.join(users)}.")
        if on:
            off = [d.module_id for d in record.dependencies
                   if not self.app.registry.get(d.module_id).enabled]  # fmt: skip
            if off:
                raise SamError(f"{record.name} needs these first: {', '.join(off)}.")
        new = copy.deepcopy(self.app.config)
        new.setdefault("modules", {})[module_id] = {"enabled": on}
        # The user pressed exactly this switch, so what it brings back needs no second question.
        agreed = (*confirmed, *allowed_again(self.app.config, new))
        return self.change({f"modules.{module_id}": {"enabled": on}}, confirmed=agreed)

    # Looking after memory

    def look_after_memory(self) -> None:
        """Now and then, and only while a model is loaded, make room if memory is short."""
        if time.monotonic() - self._memory_checked < _MEMORY_CHECK_S:
            return
        self._memory_checked = time.monotonic()
        config = self.app.config
        if not get(config, "desktop.free_memory_when_low", True):
            return
        if psutil.virtual_memory().available / 2**20 < get(config, "resources.low_ram_free_mb"):
            self.do("models", self.models.relieve, self._relieved)

    def _relieved(self, freed: Any, error: BaseException | None) -> None:
        if error is None and freed:
            self.tell("notice", f"Memory was low, so SAM freed: {', '.join(freed)}.")


def _refuse_secrets(text: str) -> None:
    """The same rule as in conversations: no logins and no card numbers, encrypted or not."""
    if is_secret(text):
        raise SamError("SAM keeps no passwords, PINs, or card numbers. That is safer.")


def for_window(text: str) -> str:
    """Replace a command of the terminal by the page of the window that does the same."""

    def page(found: re.Match[str]) -> str:
        name = _PAGES[str(found.lastgroup)]
        return {"with: ": f"on the {name} page", ": ": f" the {name} page"}.get(
            found["way"], f"{name} page"
        )

    if "sam " not in text:
        return text
    text = _UNDO.sub('in the chat by writing "undo that"', text)
    text = _ONLY_TYPED.sub(r" (the action \1)", text)
    text = _COMMANDS.sub(page, text)
    if text.endswith(" page"):
        text += "."
    for old, new in (
        (" in Chat page", " on the Chat page"),
        ("Type this in a terminal the ", "You can change that on the "),
        ("please type this in a terminal the ", "please do it on the "),
    ):
        text = text.replace(old, new)
    return text


def explain(error: BaseException) -> str:
    """An error in words for the user. Unknown ones keep their details to themselves."""
    if isinstance(error, SamError):
        return for_window(str(error))
    return f"Something went wrong ({type(error).__name__}). Details are in the log."
