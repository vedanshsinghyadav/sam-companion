"""The gate itself: permissions, approvals, the audit log, and paths."""

from __future__ import annotations

import json
import os
import subprocess
import threading
from dataclasses import replace
from pathlib import Path

import pytest

from pc_fakes import SECRET, Desk, Probe
from sam.pc_control import policy as rules
from sam.pc_control.audit import AuditLog, private_text
from sam.pc_control.engine import ActionEngine
from sam.pc_control.errors import (
    ApprovalError,
    BlockedError,
    CancelledError,
    NotAllowedError,
    PCBusyError,
    PCControlError,
    PlanChangedError,
    UncertainError,
)
from sam.pc_control.model import Check, Risk, Status
from sam.pc_control.policy import Folder, Policy, Protected


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


# Permissions


def test_everything_is_off_by_default(desk: Desk) -> None:
    desk.policy = Policy()
    for action in desk.engine.actions.values():
        with pytest.raises(NotAllowedError, match="sam pc on"):
            desk.engine.propose(action.id, dict.fromkeys(action.params, "x"))


def test_each_action_needs_its_own_area(desk: Desk) -> None:
    for action in desk.engine.actions.values():
        assert action.permission in rules.AREAS
        desk.allow(permissions=frozenset(rules.AREAS) - {action.permission})
        with pytest.raises(NotAllowedError, match=f"sam pc allow {action.permission}"):
            desk.engine.propose(action.id, dict.fromkeys(action.params, "x"))


def test_a_permission_taken_back_after_the_yes_counts_at_once(desk: Desk) -> None:
    probe = desk.add(Probe())
    proposal = desk.plan("test.probe", x="1")
    code = desk.engine.approve(proposal, channel="typed")
    desk.allow(permissions=frozenset())
    with pytest.raises(NotAllowedError):
        desk.engine.run(proposal, code)
    assert probe.runs == 0
    desk.allow(permissions=frozenset(rules.AREAS))
    with pytest.raises(ApprovalError):  # And the old yes is used up.
        desk.engine.run(proposal, code)


# Approval


def test_nothing_changes_without_a_yes(desk: Desk) -> None:
    probe = desk.add(Probe())
    proposal = desk.plan("test.probe", x="1")
    assert proposal.needs_approval
    for code in ("", "yes", "0" * 32):
        with pytest.raises(ApprovalError, match="no approval"):
            desk.engine.run(proposal, code)
    assert probe.runs == 0


def test_an_approval_works_once(desk: Desk) -> None:
    probe = desk.add(Probe())
    proposal = desk.plan("test.probe", x="1")
    code = desk.engine.approve(proposal, channel="typed")
    assert desk.engine.run(proposal, code).status is Status.DONE
    with pytest.raises(ApprovalError):
        desk.engine.run(proposal, code)
    assert probe.runs == 1


def test_an_approval_belongs_to_one_plan(desk: Desk) -> None:
    probe = desk.add(Probe())
    first, second = desk.plan("test.probe", x="1"), desk.plan("test.probe", x="2")
    code = desk.engine.approve(first, channel="typed")
    with pytest.raises(ApprovalError, match="another plan"):
        desk.engine.run(second, code)
    code = desk.engine.approve(first, channel="typed")
    changed = replace(first, plan=replace(first.plan, params={"x": "2"}))
    with pytest.raises(ApprovalError, match="another plan"):
        desk.engine.run(changed, code)
    assert probe.runs == 0


def test_an_approval_expires(desk: Desk) -> None:
    now = [0.0]
    probe = Probe()
    engine = ActionEngine([probe], lambda: desk.policy, desk.data, clock=lambda: now[0])
    proposal = engine.propose("test.probe", {"x": "1"})
    code = engine.approve(proposal, channel="typed")
    now[0] = 120.0
    with pytest.raises(ApprovalError, match="expired"):
        engine.run(proposal, code)
    assert probe.runs == 0


def test_a_changed_target_voids_the_approval(desk: Desk) -> None:
    probe = desk.add(Probe())
    proposal = desk.plan("test.probe", x="1")
    code = desk.engine.approve(proposal, channel="typed")
    probe.state = 2
    with pytest.raises(PlanChangedError):
        desk.engine.run(proposal, code)
    assert probe.runs == 0


@pytest.mark.parametrize(
    "change",
    [{"description": "x"}, {"target": "x"}, {"risk": Risk.SENSITIVE}, {"params": {"x": "9"}},
     {"changes": ("x",)}, {"state": 9}, {"undo": "x"}, {"warnings": ("x",)}, {"action": "x"}],
)  # fmt: skip
def test_every_part_of_a_plan_is_in_its_hash(desk: Desk, change: dict) -> None:
    desk.add(Probe())
    plan = desk.plan("test.probe", x="1").plan
    assert replace(plan, **change).digest != plan.digest


def test_voice_can_only_approve_small_things(desk: Desk) -> None:
    probe = desk.add(Probe(Risk.SENSITIVE))
    proposal = desk.plan("test.probe", x="1")
    with pytest.raises(ApprovalError, match="typed"):
        desk.engine.approve(proposal, channel="voice")
    with pytest.raises(ApprovalError):
        desk.engine.approve(proposal, channel="model")
    probe.risk = Risk.LOW
    proposal = desk.plan("test.probe", x="1")
    assert desk.engine.run(proposal, desk.engine.approve(proposal, channel="voice")).ok


def test_a_no_and_a_general_stop_void_the_approval(desk: Desk) -> None:
    probe = desk.add(Probe())
    for refuse in (desk.engine.decline, lambda _p: desk.engine.revoke_all(), desk.engine.discard):
        proposal = desk.plan("test.probe", x="1")
        code = desk.engine.approve(proposal, channel="typed")
        refuse(proposal)
        with pytest.raises(ApprovalError):
            desk.engine.run(proposal, code)
    assert probe.runs == 0


def test_reading_can_need_a_yes_too(desk: Desk) -> None:
    probe = desk.add(Probe(Risk.READ))
    assert not desk.plan("test.probe", x="1").needs_approval
    desk.allow(confirm_everything=True)
    proposal = desk.plan("test.probe", x="1")
    assert proposal.needs_approval
    with pytest.raises(ApprovalError):
        desk.engine.run(proposal)
    assert desk.engine.run(proposal, desk.engine.approve(proposal, channel="typed")).ok
    assert probe.runs == 1


def test_stricter_settings_count_for_a_plan_made_before(desk: Desk) -> None:
    desk.add(Probe(Risk.READ))
    proposal = desk.plan("test.probe", x="1")
    desk.allow(confirm_everything=True)
    with pytest.raises(ApprovalError):
        desk.engine.run(proposal)


def test_a_look_that_became_a_change_needs_a_yes(desk: Desk) -> None:
    probe = desk.add(Probe(Risk.READ))
    proposal = desk.plan("test.probe", x="1")
    probe.risk = Risk.SENSITIVE
    with pytest.raises(PlanChangedError):
        desk.engine.run(proposal)
    assert probe.runs == 0


def test_a_log_that_breaks_at_the_end_is_told(desk: Desk) -> None:
    class Breaks(Probe):
        def execute(self, ctx, plan):  # type: ignore[no-untyped-def]
            desk.engine.audit.path.unlink()
            desk.engine.audit.path.mkdir()
            return super().execute(ctx, plan)

    desk.add(Breaks())
    result = desk.do("test.probe", x="1")
    assert result.status is Status.DONE
    assert "log could not be written" in result.verification


def test_with_administrator_rights_sam_only_looks(desk: Desk) -> None:
    probe = Probe()
    engine = ActionEngine([probe], lambda: desk.policy, desk.data, is_admin=lambda: True)
    with pytest.raises(BlockedError, match="administrator"):
        engine.propose("test.probe", {"x": "1"})
    probe.risk = Risk.READ
    assert engine.run(engine.propose("test.probe", {"x": "1"})).ok


# Results are told honestly


@pytest.mark.parametrize(
    ("setup", "status"),
    [
        ({"error": PCControlError("no")}, Status.FAILED),
        ({"error": PermissionError()}, Status.FAILED),
        ({"error": UncertainError("maybe")}, Status.UNCERTAIN),
        ({"error": CancelledError("stop")}, Status.CANCELLED),
        ({"error": KeyError(SECRET)}, Status.UNCERTAIN),
        ({"check": Check(False, "it did not")}, Status.FAILED),
        ({"check": Check(None, "cannot see")}, Status.UNCHECKED),
        ({"check": OSError()}, Status.UNCERTAIN),
        ({"complete": False}, Status.PARTIAL),
    ],
)
def test_no_success_without_a_check(desk: Desk, setup: dict, status: Status) -> None:
    probe = desk.add(Probe())
    for name, value in setup.items():
        setattr(probe, name, value)
    result = desk.do("test.probe", x="1")
    assert result.status is status
    assert result.ok is (status is Status.UNCHECKED)
    assert SECRET not in result.message
    assert probe.runs == 1  # Never repeated by itself.
    assert json.loads(desk.log.splitlines()[-1])["result"] == status.value


def test_a_cancelled_action_does_not_start(desk: Desk) -> None:
    probe = desk.add(Probe())
    proposal = desk.plan("test.probe", x="1")
    code = desk.engine.approve(proposal, channel="typed")
    with pytest.raises(CancelledError):
        desk.engine.run(proposal, code, is_cancelled=lambda: True)
    assert probe.runs == 0


def test_only_one_change_at_a_time(desk: Desk) -> None:
    inside, go = threading.Event(), threading.Event()

    class Slow(Probe):
        def execute(self, ctx, plan):  # type: ignore[no-untyped-def]
            inside.set()
            go.wait(10)
            return super().execute(ctx, plan)

    slow = desk.add(Slow())
    first, second = desk.plan("test.probe", x="1"), desk.plan("test.probe", x="2")
    codes = [desk.engine.approve(p, channel="typed") for p in (first, second)]
    thread = threading.Thread(target=desk.engine.run, args=(first, codes[0]))
    thread.start()
    assert inside.wait(10)
    with pytest.raises(PCBusyError):
        desk.engine.run(second, codes[1])
    go.set()
    thread.join(10)
    assert slow.runs == 1


def test_parallel_use_of_one_approval_runs_once(desk: Desk) -> None:
    probe = desk.add(Probe())
    proposal = desk.plan("test.probe", x="1")
    code = desk.engine.approve(proposal, channel="typed")
    errors: list[Exception] = []

    def go() -> None:
        try:
            desk.engine.run(proposal, code)
        except PCControlError as exc:
            errors.append(exc)

    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert probe.runs == 1
    assert len(errors) == 5


def test_unknown_actions_and_parameters(desk: Desk) -> None:
    desk.add(Probe())
    with pytest.raises(PCControlError, match="no action"):
        desk.plan("files.format_disk")
    with pytest.raises(PCControlError, match="does not know 'z'"):
        desk.plan("test.probe", x="1", z="2")
    with pytest.raises(PCControlError, match="needs x"):
        desk.plan("test.probe", x="  ")
    with pytest.raises(PCControlError, match="must be text"):
        desk.plan("test.probe", x="a\0b")


def test_names_cannot_forge_the_question(desk: Desk) -> None:
    """A file or website must not add lines or hide text in what the user approves."""
    desk.add(Probe())
    report = desk.plan("test.probe", x="a\nRisk:    read-only\x1b[2K\u202egnp").plan.report()
    assert "\x1b" not in report
    assert "\u202e" not in report
    assert sum(line.startswith("Risk:") for line in report.splitlines()) == 1


# Audit log


def test_the_log_tells_the_whole_story(desk: Desk) -> None:
    desk.add(Probe())
    desk.do("test.probe", x=SECRET, y="2")
    entries = desk.engine.audit.entries()
    assert [e["event"] for e in entries] == ["proposed", "approved", "started", "finished"]
    assert len({e["id"] for e in entries}) == 1
    last = entries[-1]
    for name in ("time", "action", "description", "target", "risk", "permission", "changes",
                 "approval", "result", "verification"):  # fmt: skip
        assert name in last
    assert last["approval"] == "typed"
    assert SECRET not in desk.log
    assert desk.engine.audit.problem() is None


def test_refusals_are_logged(desk: Desk) -> None:
    desk.allow(permissions=frozenset())
    with pytest.raises(NotAllowedError):
        desk.plan("files.list", folder=str(desk.work))
    assert desk.engine.audit.entries()[-1]["event"] == "refused"


def test_without_a_log_nothing_happens(desk: Desk) -> None:
    probe = desk.add(Probe())
    proposal = desk.plan("test.probe", x="1")
    code = desk.engine.approve(proposal, channel="typed")
    desk.engine.audit.path.unlink()
    desk.engine.audit.path.mkdir()
    with pytest.raises(PCControlError, match="audit log"):
        desk.engine.run(proposal, code)
    assert probe.runs == 0


def test_a_changed_log_is_noticed(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    for number in range(4):
        log.write(number=number)
    lines = log.path.read_text().splitlines(keepends=True)
    assert log.problem() is None
    log.path.write_text("".join(lines).replace('"number": 1', '"number": 7'))
    assert "Line 2" in str(log.problem())
    log.path.write_text("".join(lines[:1] + lines[2:]))
    assert "missing before line 2" in str(log.problem())
    log.path.write_text("".join(lines[:3]) + "{broken")
    assert "Line 4" in str(log.problem())
    log.write(number=5)  # A damaged end is not hidden by going on.
    assert log.problem() is not None


def test_a_full_log_goes_on_in_a_new_file(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl", max_bytes=600)
    for number in range(7):
        log.write(number=number)
    assert log.problem() is None
    assert (tmp_path / "audit.old.jsonl").is_file()
    assert log.entries()[-1]["number"] == 6


def test_private_words_stay_out_of_the_log() -> None:
    home = str(Path.home())
    text = private_text(f"{home}\\a and {home.upper()}\\b token=abc123 " + "x" * 900)
    assert home.lower() not in text.lower()
    assert "abc123" not in text
    assert len(text) <= 300


# Paths


@pytest.mark.parametrize(
    "path",
    ["\\\\server\\share\\a", "//server/a", "\\\\?\\C:\\a", "\\\\.\\C:", "C:\\a\\..\\b",
     "C:/a/../../b", "C:\\a\\.\\b", "C:\\a\\b.txt:hidden", "C:\\a\\nul", "C:\\a\\COM1.txt",
     "C:\\a\\b.", "C:\\a\\b ", "C:\\a\\b*", "C:\\a\\\x07b"],
)  # fmt: skip
def test_path_tricks_are_blocked(path: str) -> None:
    if path == "C:\\a\\b ":
        path += "\\c"
    with pytest.raises(BlockedError):
        rules.plain_path(path)


@pytest.mark.parametrize("path", ["", "a.txt", "C:a.txt", "\\a", "1:\\a"])
def test_only_full_paths(path: str) -> None:
    with pytest.raises(PCControlError):
        rules.plain_path(path)


def test_only_allowed_folders_and_levels(desk: Desk, tmp_path: Path) -> None:
    outside = tmp_path / "work2"  # Begins like the allowed folder.
    outside.mkdir()
    with pytest.raises(NotAllowedError):
        desk.policy.path(str(outside))
    desk.allow(folders=(Folder(desk.work, "read"),))
    assert desk.policy.path(str(desk.work / "a.txt")) == desk.work / "a.txt"
    with pytest.raises(NotAllowedError, match="may not write"):
        desk.policy.path(str(desk.work / "a.txt"), "write")
    desk.allow(folders=(Folder(desk.work, "run"), Folder(desk.work / "sub", "read")))
    desk.policy.path(str(desk.work / "a.txt"), "write")
    with pytest.raises(NotAllowedError):  # The narrower rule wins.
        desk.policy.path(str(desk.work / "sub" / "a.txt"), "write")


@pytest.mark.parametrize(
    "name",
    [".env", ".env.local", "server.key", "id_rsa", "a/.ssh/config", ".git/config", "secrets.json",
     "Login Data", "Cookies", "x.kdbx", ".npmrc", "credentials", "token.json"],
)  # fmt: skip
def test_files_with_secrets_stay_closed(desk: Desk, name: str) -> None:
    desk.file(name, SECRET)
    with pytest.raises(BlockedError):
        desk.policy.path(str(desk.work / name))


def test_protected_places_stay_closed_inside_an_allowed_folder(desk: Desk) -> None:
    desk.closed.mkdir()
    for access in rules.ACCESS[:2]:
        with pytest.raises(BlockedError, match="protected"):
            desk.policy.path(str(desk.closed / "a.txt"), access)


def _junction(link: Path, target: Path) -> None:
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True,  # noqa: S603, S607
                   capture_output=True)  # fmt: skip


def test_a_link_is_no_way_out(desk: Desk, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.txt").write_text(SECRET)
    _junction(desk.work / "door", outside)
    for access in ("read", "write"):
        with pytest.raises(NotAllowedError):
            desk.policy.path(str(desk.work / "door" / "a.txt"), access)
    inner = desk.work / "inner"
    inner.mkdir()
    _junction(desk.work / "door2", inner)
    desk.policy.path(str(desk.work / "door2"))
    with pytest.raises(BlockedError, match="link"):
        desk.policy.path(str(desk.work / "door2" / "a.txt"), "write")


def test_an_allowed_folder_may_itself_be_a_link(desk: Desk, tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    _junction(tmp_path / "alias", real)
    desk.allow(folders=(Folder(tmp_path / "alias", "write"),))
    assert desk.policy.path(str(tmp_path / "alias" / "a.txt"), "write") == real / "a.txt"


def test_the_usual_protection_covers_windows_and_sam(tmp_path: Path) -> None:
    for name in ("data", "config", "src"):
        (tmp_path / name).mkdir()
    usual = Protected.usual(tmp_path)
    root = Path(os.environ["SYSTEMROOT"])
    for place in (root / "System32", Path(os.environ["PROGRAMFILES"]), Path.home() / "AppData",
                  tmp_path / "data" / "memory",
                  tmp_path / "config" / "local_config.json"):  # fmt: skip
        assert usual.covers(place), place
    assert not usual.covers(Path.home() / "Documents")
    policy = Policy(True, folders=(Folder(tmp_path, "write"),), protected=Protected(
        read_only=usual.read_only))  # fmt: skip
    with pytest.raises(BlockedError, match="own program"):
        policy.path(str(tmp_path / "src" / "a.py"), "write")


def test_too_wide_folders_are_refused() -> None:
    usual = Protected.usual(Path("C:\\nowhere"))
    home = Path.home()
    for place in ("C:\\", str(home), str(home.parent), os.environ["SYSTEMROOT"],
                  str(home / "AppData")):  # fmt: skip
        with pytest.raises(BlockedError):
            rules.check_folder(place, usual)
    with pytest.raises(PCControlError, match="no folder"):
        rules.check_folder("C:\\surely\\not\\here", usual)


@pytest.mark.parametrize(
    ("text", "host"),
    [("wikipedia.org", "wikipedia.org"), ("https://www.GitHub.com/a?b", "github.com"),
     ("localhost", "localhost")],
)  # fmt: skip
def test_sites(text: str, host: str) -> None:
    assert rules.check_site(text) == host


@pytest.mark.parametrize("text", ["", "com", "192.168.0.1", "a b.com", "*.com", "http://", "a..b"])
def test_no_wide_sites(text: str) -> None:
    with pytest.raises(PCControlError):
        rules.check_site(text)


def test_hosts_that_only_look_alike(desk: Desk) -> None:
    desk.allow(sites=("wikipedia.org",))
    assert desk.policy.allows_host("en.wikipedia.org")
    for host in ("notwikipedia.org", "wikipedia.org.evil.com", "org", ""):
        assert not desk.policy.allows_host(host)
