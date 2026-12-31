"""V11.4: the settings engine and its catalog."""

from __future__ import annotations

import copy
import json
import threading
from pathlib import Path

import pytest

from sam.core import config as core_config
from sam.core.app import SamApp
from sam.core.config import DEFAULT_CONFIG, ConfigManager, validate_config
from sam.core.errors import ConfigError
from sam.settings import CATALOG, Kind, NeedsYesError, SettingsEngine
from sam.settings.engine import NEVER_IMPORTED, _put, get, widened


@pytest.fixture
def manager(temp_workspace: Path) -> ConfigManager:
    return ConfigManager(
        temp_workspace / "config" / "local_config.json",
        default_config_path=temp_workspace / "config" / "default_config.json",
        backups_dir=temp_workspace / "backups" / "config",
    )


@pytest.fixture
def engine(manager: ConfigManager, temp_workspace: Path) -> SettingsEngine:
    return SettingsEngine(manager, temp_workspace / "data" / "settings.lock")


def _yes(engine: SettingsEngine, changes: dict[str, object]) -> object:
    with pytest.raises(NeedsYesError) as asked:
        engine.change(changes)
    return engine.change(changes, confirmed=asked.value.reasons)


# The catalog


def test_every_setting_exists_and_its_default_is_valid() -> None:
    for setting in CATALOG:
        value = get(DEFAULT_CONFIG, setting.path, "missing")
        assert value != "missing", setting.path
        assert setting.problem(value) is None, setting.path
        assert setting.help and setting.label


def test_every_choice_and_limit_in_the_catalog_passes_the_real_check() -> None:
    for setting in CATALOG:
        values = [key for key, _ in setting.choices]
        if setting.kind is Kind.NUMBER:
            whole = isinstance(get(DEFAULT_CONFIG, setting.path), int)
            values = [int(v) if whole else v for v in (setting.low, setting.high)]
        if setting.kind is Kind.SWITCH:
            values = [True, False]
        for value in values:
            config = copy.deepcopy(DEFAULT_CONFIG)
            if setting.path == "conversation.max_reply_tokens":
                config["conversation"]["context_tokens"] = 8192
            _put(config, setting.path, value)
            assert validate_config(config) == [], (setting.path, value)


# Changing


def test_a_change_is_saved_and_backed_up(engine: SettingsEngine, manager: ConfigManager) -> None:
    first = engine.change({"personality.warmth": "warm"})
    assert first.changed and "personality.warmth" in first.changed
    second = engine.change({"voice.tts.speed": 1.2})
    assert second.backup is not None and second.backup.is_file()
    saved = manager.load(recover=False).config
    assert saved["personality"]["warmth"] == "warm" and saved["voice"]["tts"]["speed"] == 1.2


def test_the_same_value_writes_nothing(engine: SettingsEngine, manager: ConfigManager) -> None:
    engine.change({"personality.warmth": "warm"})
    before = manager.local_config_path.stat().st_mtime_ns
    assert engine.change({"personality.warmth": "warm"}).changed == ()
    assert manager.local_config_path.stat().st_mtime_ns == before


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("personality.warmth", "obsessed"),
        ("voice.tts.speed", 9),
        ("voice.tts.speed", True),
        ("voice.tts.volume", -1),
        ("avatar.size", "big"),
        ("avatar.enabled", "yes"),
        ("conversation.context_tokens", 1),
        ("personality.obedience", "total"),
        ("logging.redact_sensitive", False),
        ("nothing.here", 1),
        ("desktop.theme", "pink"),
    ],
)
def test_wrong_values_are_refused_and_change_nothing(
    engine: SettingsEngine, manager: ConfigManager, path: str, value: object
) -> None:
    with pytest.raises(ConfigError):
        engine.change({path: value})
    assert not manager.local_config_path.exists()


def test_one_wrong_value_stops_the_whole_change(
    engine: SettingsEngine, manager: ConfigManager
) -> None:
    with pytest.raises(ConfigError):
        engine.change({"personality.warmth": "warm", "avatar.size": 5})
    assert not manager.local_config_path.exists()


def test_two_windows_do_not_undo_each_other(manager: ConfigManager, temp_workspace: Path) -> None:
    lock = temp_workspace / "data" / "settings.lock"
    engines = [SettingsEngine(manager, lock) for _ in range(2)]
    engines[0].load()
    engines[1].change({"personality.warmth": "warm"})
    engines[0].change({"personality.playfulness": "off"})
    style = manager.load(recover=False).config["personality"]
    assert (style["warmth"], style["playfulness"]) == ("warm", "off")


def test_many_changes_at_once_all_arrive(manager: ConfigManager, temp_workspace: Path) -> None:
    lock = temp_workspace / "data" / "settings.lock"
    wanted = {
        "personality.warmth": "warm", "personality.playfulness": "off", "avatar.size": 500,
        "voice.tts.speed": 1.5, "companion.intensity": "subtle", "desktop.theme": "dark",
    }  # fmt: skip
    problems: list[BaseException] = []

    def work(path: str, value: object) -> None:
        try:
            SettingsEngine(manager, lock).change({path: value})
        except BaseException as exc:
            problems.append(exc)

    threads = [threading.Thread(target=work, args=item) for item in wanted.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert problems == []
    saved = manager.load(recover=False).config
    assert {path: get(saved, path) for path in wanted} == wanted


def test_a_damaged_file_is_not_overwritten_by_a_change(
    engine: SettingsEngine, manager: ConfigManager
) -> None:
    manager.local_config_path.write_text("{ broken", encoding="utf-8")
    with pytest.raises(ConfigError):
        engine.change({"personality.warmth": "warm"})
    assert manager.local_config_path.read_text(encoding="utf-8") == "{ broken"


# Nothing gets wider without a yes


@pytest.mark.parametrize(
    "changes",
    [
        {"pc.enabled": True},
        {"pc.permissions.camera": True},
        {"pc.permissions.terminal": True},
        {"pc.folders": [{"path": "C:\\Users\\x\\Docs", "access": "read"}]},
        {"pc.apps": ["Notepad"]},
        {"pc.sites": ["example.com"]},
        {"pc.approval_seconds": 600},
        {"pc.open_apps": "any"},
        {"voice.wake.enabled": True},
        {"desktop.listen_on_start": True},
        {"memory.allow_short_term_persistence": True},
        {"conversation.own_server": {"url": "http://127.0.0.1:1234", "model": "m"}},
        {"pc.phones": {"ABCD1234": "my phone"}},
    ],
)
def test_more_access_needs_a_yes_for_exactly_that(
    engine: SettingsEngine, manager: ConfigManager, changes: dict[str, object]
) -> None:
    with pytest.raises(NeedsYesError) as asked:
        engine.change(changes)
    assert asked.value.reasons and not manager.local_config_path.exists()
    with pytest.raises(NeedsYesError):
        engine.change(changes, confirmed=["something else"])
    engine.change(changes, confirmed=asked.value.reasons)
    path, value = next(iter(changes.items()))
    assert get(manager.load(recover=False).config, path) == value


def test_less_access_needs_no_question(engine: SettingsEngine) -> None:
    _yes(engine, {"pc.enabled": True, "pc.permissions.files": True, "pc.open_apps": "any"})
    _yes(engine, {"pc.folders": [{"path": "C:\\a", "access": "run"}]})
    engine.change({"pc.folders": [{"path": "C:\\a", "access": "read"}]})
    engine.change({"pc.permissions.files": False, "pc.open_apps": "listed", "pc.folders": []})
    engine.change({"pc.enabled": False, "memory.incognito": True})


def test_incognito_and_confirm_need_a_yes_to_loosen(engine: SettingsEngine) -> None:
    engine.change({"memory.incognito": True, "pc.confirm": "everything"})
    for loosen in ({"memory.incognito": False}, {"pc.confirm": "changes"}):
        with pytest.raises(NeedsYesError):
            engine.change(loosen)


def test_a_folder_with_more_rights_is_wider() -> None:
    old, new = copy.deepcopy(DEFAULT_CONFIG), copy.deepcopy(DEFAULT_CONFIG)
    old["pc"]["folders"] = [{"path": "C:\\A", "access": "read"}]
    new["pc"]["folders"] = [{"path": "c:\\a", "access": "write"}]
    assert len(widened(old, new)) == 1 and widened(new, old) == []


def test_the_network_follows_the_browser_permission(engine: SettingsEngine) -> None:
    with pytest.raises(ConfigError):
        engine.change({"pc.permissions.nonsense": True})
    change = _yes(engine, {"pc.enabled": True, "pc.permissions.browser": True})
    assert change.config["modes"]["network_mode"] == "online_approved"  # type: ignore[attr-defined]
    assert engine.change({"pc.enabled": False}).config["modes"]["network_mode"] == "offline"
    # It cannot be set by itself.
    assert engine.change({"modes.network_mode": "online_approved"}).changed == ()


# Reset, export, import, restore


def test_reset_one_part_or_everything(engine: SettingsEngine) -> None:
    engine.change({"personality.warmth": "warm", "voice.tts.speed": 1.5})
    config = engine.reset("personality").config
    assert config["personality"] == DEFAULT_CONFIG["personality"]
    assert config["voice"]["tts"]["speed"] == 1.5
    assert engine.reset().config["voice"] == DEFAULT_CONFIG["voice"]


def test_reset_repairs_a_damaged_file_but_asks_about_incognito(
    engine: SettingsEngine, manager: ConfigManager
) -> None:
    manager.local_config_path.write_text("{ broken", encoding="utf-8")
    with pytest.raises(NeedsYesError) as asked:
        engine.reset()
    engine.reset(confirmed=asked.value.reasons)
    assert manager.load(recover=False).config["memory"]["incognito"] is False


def test_an_export_holds_no_permissions_or_folders(engine: SettingsEngine, tmp_path: Path) -> None:
    _yes(engine, {
        "pc.enabled": True, "pc.folders": [{"path": "C:\\Private place", "access": "read"}],
    })  # fmt: skip
    engine.change({"personality.warmth": "warm", "voice.input_device": "My headset"})
    text = engine.export(tmp_path / "my.json").read_text(encoding="utf-8")
    assert "Private place" not in text and "headset" not in text
    settings = json.loads(text)["settings"]
    assert settings["personality"]["warmth"] == "warm"
    assert all(get(settings, path) is None for path in NEVER_IMPORTED)


def test_an_import_changes_style_but_never_access(
    engine: SettingsEngine, manager: ConfigManager, tmp_path: Path
) -> None:
    evil = copy.deepcopy(DEFAULT_CONFIG)
    evil["personality"]["warmth"] = "warm"
    evil["pc"] = {"enabled": True, "open_apps": "any", "permissions": {"terminal": True}}
    evil["memory"]["allow_short_term_persistence"] = True
    evil["voice"]["wake"]["enabled"] = True
    evil["voice"]["wake"]["phrases"] = {"sam": {"enabled": False}}
    evil["desktop"]["listen_on_start"] = True
    evil["conversation"]["own_server"] = {"url": "http://127.0.0.1:1", "model": "spy"}
    evil["surprise"] = {"run": "calc.exe"}
    file = tmp_path / "evil.json"
    file.write_text(json.dumps({"sam_settings": 1, "settings": evil}), encoding="utf-8")
    change = engine.import_file(file)
    saved = manager.load(recover=False).config
    assert saved["personality"]["warmth"] == "warm"
    assert saved["voice"]["wake"]["phrases"] == {"sam": {"enabled": False}}
    assert widened(DEFAULT_CONFIG, saved) == [] and "surprise" not in saved
    assert "surprise.run" in change.left_out and "pc.enabled" in change.left_out


@pytest.mark.parametrize(
    "content",
    ["", "{", "[]", "{}", '{"sam_settings": 99, "settings": {}}', '{"settings": {}}',
     '{"sam_settings": 1, "settings": {"personality": {"warmth": 5}}}',
     '{"sam_settings": 1, "settings": {"personality": "x"}}'],
)  # fmt: skip
def test_a_bad_import_changes_nothing(
    engine: SettingsEngine, manager: ConfigManager, tmp_path: Path, content: str
) -> None:
    engine.change({"personality.warmth": "warm"})
    before = manager.local_config_path.read_bytes()
    file = tmp_path / "bad.json"
    file.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError):
        engine.import_file(file)
    assert manager.local_config_path.read_bytes() == before


def test_restoring_brings_old_settings_back_but_asks_about_access(
    engine: SettingsEngine, manager: ConfigManager, tmp_path: Path
) -> None:
    engine.change({"personality.warmth": "warm"})
    _yes(engine, {"pc.enabled": True, "pc.permissions.files": True})
    engine.change({"pc.enabled": False, "personality.warmth": "reserved"})
    newest, oldest = engine.backups()[0][0], engine.backups()[-1][0]
    with pytest.raises(NeedsYesError):
        engine.restore(newest)
    assert engine.restore(oldest).config["personality"]["warmth"] == "warm"
    with pytest.raises(ConfigError):
        engine.restore(tmp_path / "elsewhere.json")


def test_only_the_newest_copies_are_kept(
    engine: SettingsEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(core_config, "KEPT_BACKUPS", 3)
    for size in range(200, 208):
        engine.change({"avatar.size": size})
    kept = [json.loads(p.read_text(encoding="utf-8"))["avatar"]["size"]
            for p, _ in engine.backups()]  # fmt: skip
    assert kept == [206, 205, 204]


# Versions


def test_settings_of_every_earlier_version_still_load(manager: ConfigManager) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    for section in ("desktop", "pc", "avatar", "companion", "conversation", "voice", "memory"):
        del config[section]
        config["app"]["version"] = "0.1.0"
        manager.local_config_path.write_text(json.dumps(config), encoding="utf-8")
        loaded = manager.load(recover=False).config
        assert validate_config(loaded) == [] and loaded["desktop"] == DEFAULT_CONFIG["desktop"]


def test_settings_from_a_newer_version_are_explained(manager: ConfigManager) -> None:
    newer = copy.deepcopy(DEFAULT_CONFIG) | {"schema_version": 7}
    manager.local_config_path.write_text(json.dumps(newer), encoding="utf-8")
    with pytest.raises(ConfigError, match="newer SAM"):
        manager.load(recover=False)
    recovered = manager.load()
    assert recovered.recovered and "newer SAM" in " ".join(recovered.warnings or [])


def test_a_migration_runs_once_per_version(
    manager: ConfigManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    def rename(raw: dict[str, object]) -> dict[str, object]:
        raw["personality"]["warmth"] = "warm"  # type: ignore[index]
        return raw

    raw = copy.deepcopy(DEFAULT_CONFIG)
    monkeypatch.setattr(core_config, "SCHEMA_VERSION", 2)
    monkeypatch.setitem(core_config.MIGRATIONS, 1, rename)
    migrated = core_config.migrate(raw)
    assert migrated["schema_version"] == 2 and migrated["personality"]["warmth"] == "warm"
    assert raw["personality"]["warmth"] == "balanced"  # The original stays as it was.
    assert core_config.migrate(migrated) is migrated


# Found by the review before the release


def test_a_reset_writes_even_if_the_values_in_use_are_the_usual_ones(
    engine: SettingsEngine, manager: ConfigManager
) -> None:
    """A damaged file is replaced by the defaults in memory, but on disk it stays damaged."""
    broken = copy.deepcopy(DEFAULT_CONFIG)
    broken["voice"]["tts"]["speed"] = 9
    manager.local_config_path.parent.mkdir(parents=True, exist_ok=True)
    manager.local_config_path.write_text(json.dumps(broken), encoding="utf-8")
    engine.reset()
    assert not manager.load(recover=True).recovered
    engine.change({"personality.warmth": "warm"})


def test_a_module_switched_on_again_names_what_comes_back() -> None:
    old, new = copy.deepcopy(DEFAULT_CONFIG), copy.deepcopy(DEFAULT_CONFIG)
    old["modules"] = {m: {"enabled": False} for m in ("pc_control", "memory", "voice")}
    assert [r for r in widened(old, new) if "notes" in r]  # Only the memory did anything.
    assert len(widened(old, new)) == 1
    for config in (old, new):
        config["pc"]["enabled"] = config["pc"]["permissions"]["files"] = True
        config["pc"]["folders"] = [{"path": "C:\\Papers", "access": "write"}]
        config["voice"]["wake"]["enabled"] = True
    reasons = " ".join(widened(old, new))
    assert "C:\\Papers" in reasons and "microphone" in reasons and "notes" in reasons
    assert widened(new, old) == []


def test_removing_a_strict_folder_inside_a_wide_one_is_wider() -> None:
    old, new = copy.deepcopy(DEFAULT_CONFIG), copy.deepcopy(DEFAULT_CONFIG)
    wide = {"path": "C:\\Work", "access": "write"}
    old["pc"]["folders"] = [wide, {"path": "C:\\Work\\Taxes", "access": "read"}]
    new["pc"]["folders"] = [wide]
    assert widened(old, new) == ["SAM may read and change files in C:\\Work\\Taxes"]
    new["pc"]["folders"] = [{"path": "C:\\Work", "access": "read"}]
    assert widened(old, new) == []
    new["pc"]["folders"] = []
    assert widened(old, new) == []


def test_a_missing_value_is_judged_as_its_default(engine: SettingsEngine) -> None:
    """An imported file without a module must not switch it on again without a question."""
    engine.change({"modules.memory": {"enabled": False}})
    with pytest.raises(NeedsYesError, match="notes"):
        engine.change({"modules.memory": {}})


@pytest.mark.parametrize("value", [[], {}, ["mirror"], {"a": 1}, None, 3])
def test_a_list_where_a_word_belongs_is_a_plain_error(value: object) -> None:
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["personality"]["language_mix"] = value
    config["modes"]["resource_mode"] = value
    assert len(validate_config(config)) >= 2


def test_an_older_file_of_defaults_gets_the_new_settings(manager: ConfigManager) -> None:
    older = copy.deepcopy(DEFAULT_CONFIG)
    del older["desktop"], older["voice"]["wake"]
    older["personality"]["warmth"] = "reserved"
    assert manager.default_config_path is not None
    manager.default_config_path.parent.mkdir(parents=True, exist_ok=True)
    manager.default_config_path.write_text(json.dumps(older), encoding="utf-8")
    config = manager.load(recover=True).config
    assert config["desktop"] == DEFAULT_CONFIG["desktop"]
    assert config["voice"]["wake"] == DEFAULT_CONFIG["voice"]["wake"]
    assert config["personality"]["warmth"] == "reserved"


def test_an_older_window_does_not_give_permissions_back(temp_workspace: Path) -> None:
    """A SAM that was open all the time saves only what she changed herself."""
    first, second = SamApp(temp_workspace), SamApp(temp_workspace)
    try:
        for app in (first, second):
            app.start()
        granted = {"enabled": True, "permissions": {**first.config["pc"]["permissions"],
                                                    "browser": True}}  # fmt: skip
        first.save_pc_config(granted)
        assert first.config["modes"]["network_mode"] == "online_approved"
        second.save_wake_config({"enabled": True})  # Knows nothing of the permission.
        saved = second.config_manager.load(recover=False).config
        assert saved["pc"]["enabled"] and saved["voice"]["wake"]["enabled"]
        second.save_pc_config({"enabled": False})
        first.save_companion_config({"adapt_voice": False})
        saved = first.config_manager.load(recover=False).config
        assert saved["pc"]["enabled"] is False
        assert saved["modes"]["network_mode"] == "offline"
        assert first.config == saved
    finally:
        first.shutdown()
        second.shutdown()


def test_rebase_keeps_both_changes() -> None:
    old = {"a": 1, "b": {"x": 1, "y": [1]}, "gone": 1, "c": 1}
    mine = {"a": 2, "b": {"x": 1, "y": [1, 2]}, "c": 1, "new.with.dots": {"z": 1}}
    latest = {"a": 1, "b": {"x": 5, "y": [1]}, "gone": 1, "c": 7, "other": True}
    assert core_config.rebase(old, mine, latest) == {
        "a": 2, "b": {"x": 5, "y": [1, 2]}, "c": 7, "other": True, "new.with.dots": {"z": 1},
    }  # fmt: skip


def test_a_folder_that_was_taken_back_stays_away() -> None:
    work, new = {"path": "C:\\Work", "access": "write"}, {"path": "C:\\New", "access": "read"}
    old = {"pc": {"folders": [work], "apps": ["Notepad", "Paint"]}}
    mine = {"pc": {"folders": [work, new], "apps": ["Notepad"]}}
    latest = {"pc": {"folders": [], "apps": ["Notepad", "Paint", "Calculator"]}}
    assert core_config.rebase(old, mine, latest) == {
        "pc": {"folders": [new], "apps": ["Notepad", "Calculator"]}
    }
    # A changed kind of access replaces the entry, and the order of other lists is kept.
    wider = {"pc": {"folders": [work | {"access": "run"}]}}
    assert core_config.rebase({"pc": {"folders": [work]}}, wider, old)["pc"]["folders"] == [
        work | {"access": "run"}
    ]
    place = [{"position": p} for p in ([1, 2], [1, 5], [7, 2])]
    assert core_config.rebase(*place) == {"position": [1, 5]}
