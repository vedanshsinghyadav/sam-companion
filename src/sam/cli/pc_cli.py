"""`sam pc`: what SAM may do on this computer, and doing it (SAM V9).

A yes is only accepted from a person at the terminal. No option of an action skips the question.
Only opening apps can go without one, after the user typed `sam pc open-apps any`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from typing import Any

from sam.cli.memory_cli import _read_stdin_utf8
from sam.core.app import SamApp
from sam.pc_control.errors import PCControlError
from sam.pc_control.policy import ACCESS, AREAS, CONFIRM, OPEN_APPS, check_folder, check_site

EmitFn = Callable[..., None]
_TASKS = {
    "explain": "Explain in simple words what this file does.",
    "summarize": "Summarize this text in a few sentences.",
    "improve": "Suggest up to three concrete improvements for this code, with short examples.",
}


def add_pc_subparser(sub: argparse._SubParsersAction[Any]) -> None:
    """Attach `sam pc` to the main CLI parser."""
    parser = sub.add_parser("pc", help="Let SAM look at and act on this PC, with permission (V9).")
    commands = parser.add_subparsers(dest="pc_command")
    commands.add_parser("status", help="Show what SAM may do.")
    commands.add_parser("on", help="Allow PC control. Each area still needs its own permission.")
    commands.add_parser("off", help="Turn PC control off. Your lists are kept.")
    for name, about in (("allow", "Give"), ("forbid", "Take back")):
        area = commands.add_parser(name, help=f"{about} a permission: {', '.join(AREAS)}.")
        area.add_argument("area", choices=tuple(AREAS))
    folder = commands.add_parser("folder", help="Folders that SAM may use.")
    folder.add_argument("change", choices=("add", "remove"))
    folder.add_argument("path", help="A full path, or downloads, documents, desktop, pictures.")
    folder.add_argument("--access", choices=ACCESS, default="read",
                        help="read, write (includes read), or run programs there.")  # fmt: skip
    for name, about in (("app", "Apps that SAM may open and close."),
                        ("site", "Websites that SAM may open.")):  # fmt: skip
        entry = commands.add_parser(name, help=about)
        entry.add_argument("change", choices=("add", "remove"))
        entry.add_argument("name")
    confirm = commands.add_parser("confirm", help="Ask before changes, or before everything.")
    confirm.add_argument("level", choices=CONFIRM)
    opening = commands.add_parser(
        "open-apps",
        help="any: open every installed app without asking. listed: only allowed apps, and ask.",
    )
    opening.add_argument("which", choices=OPEN_APPS)
    commands.add_parser("revoke", help="Take back every permission and empty all lists.")
    commands.add_parser("actions", help="List everything SAM can do on the PC.")
    do = commands.add_parser(
        "do", help="Do one action, such as: do files.find folder=downloads name=*.pdf",
        epilog="Write a value as - to read it from the standard input.",
    )  # fmt: skip
    do.add_argument("action")
    do.add_argument("values", nargs="*", metavar="NAME=VALUE")
    do.add_argument("--plan", action="store_true", help="Only show what would happen.")
    flow = commands.add_parser("workflow", help="List the workflows, or run one.")
    flow.add_argument("name", nargs="?")
    flow.add_argument("values", nargs="*", metavar="NAME=VALUE")
    flow.add_argument("--plan", action="store_true", help="Only show what would happen.")
    new = commands.add_parser(
        "workflow-add",
        help='Save your own workflow: workflow-add study "apps.open name=notepad" "…"',
    )
    new.add_argument("name")
    new.add_argument("steps", nargs="+", metavar="STEP", help='Such as "apps.open name=notepad".')
    old = commands.add_parser("workflow-remove", help="Remove one of your own workflows.")
    old.add_argument("name")
    history = commands.add_parser("history", help="Show the log of actions.")
    history.add_argument("--limit", type=int, default=20)
    explain = commands.add_parser("explain", help="Let the local AI model explain a file.")
    explain.add_argument("path")
    explain.add_argument("--task", choices=tuple(_TASKS), default="explain")
    commands.add_parser("shell", help="Several actions in a row, with SAM's browser kept open.")


def _notice(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _values(pairs: Sequence[str]) -> dict[str, str]:
    found = {}
    for pair in pairs:
        name, sign, value = pair.partition("=")
        if not sign:
            raise PCControlError(f"Please write NAME=VALUE instead of {pair[:40]!r}.")
        found[name] = _read_stdin_utf8() if value == "-" else value
    return found


def _said_yes(report: str) -> bool:
    """Show the whole plan and ask the person at the terminal. Anything but yes means no."""
    _notice(report)
    if not sys.stdin.isatty():
        _notice("\nThis needs a yes at the terminal, so nothing was done.")
        return False
    try:
        answer = input("\nDo exactly this? Type yes or no: ")
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.strip().lower() in ("yes", "y", "haan", "han", "हाँ", "हां")


def _pc(app: SamApp) -> Any:
    pc = app.pc_control
    if pc is None:
        raise PCControlError(
            "PC control is not available. Turn the module on with: sam modules --enable pc_control"
        )
    return pc


class _Stop:
    """Ctrl+C stops the action between two steps, instead of ending SAM in the middle."""

    def __init__(self) -> None:
        self.asked = False

    def __enter__(self) -> _Stop:
        import signal

        def stop(_number: int, _frame: object) -> None:
            self.asked = True

        self._signal = signal
        try:
            self._before = signal.signal(signal.SIGINT, stop)
        except ValueError:  # Not on the main thread.
            self._before = None
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._before is not None:
            self._signal.signal(self._signal.SIGINT, self._before)

    def __call__(self) -> bool:
        return self.asked


def _do(app: SamApp, action: str, values: dict[str, str], *, plan_only: bool) -> dict[str, Any]:
    engine = _pc(app).engine
    proposal = engine.propose(action, values)
    if plan_only:
        _notice(proposal.plan.report())
        engine.decline(proposal)
        return {"ok": True, "status": "only planned", "needs_yes": proposal.needs_approval}
    code = ""
    if proposal.needs_approval:
        if not _said_yes(proposal.plan.report()):
            engine.decline(proposal)
            return {"ok": False, "status": "declined", "message": "I did nothing."}
        code = engine.approve(proposal, channel="typed")
    with _Stop() as stop:
        return dict(engine.run(proposal, code, is_cancelled=stop).to_dict())


def _workflow(
    app: SamApp, name: str | None, values: dict[str, str], *, plan_only: bool
) -> dict[str, Any]:
    flows = _pc(app).workflows
    if name is None:
        known = {
            f.name: {"about": f.about, "takes": list(f.params)} for f in flows.known().values()
        }
        return {"ok": True, "workflows": known}
    plan = flows.propose(name, values)
    codes: list[str] = []
    if plan_only:
        _notice(plan.report())
        flows.decline(plan)
        return {"ok": True, "status": "only planned"}
    if plan.needs_approval:
        if not _said_yes(plan.report()):
            flows.decline(plan)
            return {"ok": False, "status": "declined", "message": "I did nothing."}
        codes = flows.approve(plan, channel="typed")
    with _Stop() as stop:
        outcome = flows.run(
            plan, codes, is_cancelled=stop,
            on_step=lambda n, s: _notice(f"Step {n}: {s.plan.description} …"),
        )  # fmt: skip
    return dict(outcome.to_dict())


def _change(app: SamApp, args: argparse.Namespace) -> dict[str, Any]:
    """Change the settings. Every change is what the user typed, nothing more."""
    pc, command = app.config.get("pc", {}), args.pc_command
    if command in ("on", "off"):
        app.save_pc_config({"enabled": command == "on"})
    elif command in ("allow", "forbid"):
        permissions = dict(pc.get("permissions", {})) | {args.area: command == "allow"}
        app.save_pc_config({"permissions": permissions})
        if command == "allow":
            _notice(f"SAM may now {AREAS[args.area]}.")
    elif command == "confirm":
        app.save_pc_config({"confirm": args.level})
    elif command == "open-apps":
        app.save_pc_config({"open_apps": args.which})
        if args.which == "any":
            _notice("SAM now opens any installed app at once, for anybody she hears. Closing still "
                    "needs an allowed app and a yes. Undo this with: sam pc open-apps listed")
            if not app.config["pc"].get("permissions", {}).get("apps"):
                _notice("She may not use apps yet. Allow it with: sam pc allow apps")
            if app.config["pc"].get("confirm") == "everything":
                _notice("She still asks, because of: sam pc confirm everything")
    elif command == "revoke":
        from sam.core.config import DEFAULT_CONFIG

        app.save_pc_config(json.loads(json.dumps(DEFAULT_CONFIG["pc"])))
        _pc(app).home_key.remove()
    elif command == "folder":
        app.save_pc_config({"folders": _folders(app, args, list(pc.get("folders", [])))})
    elif command in ("workflow-add", "workflow-remove"):
        app.save_pc_config({"workflows": _own_workflows(app, args, dict(pc.get("workflows", {})))})
    elif command == "app":
        name, listed = args.name, list(pc.get("apps", []))
        if args.change == "add":
            name = _pc(app).catalog.find(name).name
        kept = [n for n in listed if n.casefold() != name.casefold()]
        if args.change == "remove" and len(kept) == len(listed):
            raise PCControlError(f"{name} is not on the list.")
        app.save_pc_config({"apps": kept + ([name] if args.change == "add" else [])})
    else:
        site, sites = check_site(args.name), list(pc.get("sites", []))
        kept = [s for s in sites if s != site]
        if args.change == "remove" and len(kept) == len(sites):
            raise PCControlError(f"{site} is not on the list.")
        app.save_pc_config({"sites": kept + ([site] if args.change == "add" else [])})
    if app.config["pc"]["enabled"] is False and command not in ("off", "revoke", "forbid"):
        _notice("PC control itself is still off. Turn it on with: sam pc on")
    return {"ok": True} | app.pc_status()


def _own_workflows(
    app: SamApp, args: argparse.Namespace, listed: dict[str, Any]
) -> dict[str, Any]:
    name = " ".join(args.name.casefold().split())
    if args.pc_command == "workflow-remove":
        if name not in listed:
            raise PCControlError(f"You have no own workflow called '{name}'.")
        del listed[name]
        return listed
    pc, steps = _pc(app), []
    if name in pc.workflows.known():
        raise PCControlError(f"There is already a workflow called '{name}'.")
    for step in args.steps:
        action, *values = _split(step)
        if action not in pc.engine.actions:
            raise PCControlError(f"There is no action {action!r}. See: sam pc actions")
        params = pc.engine.actions[action].clean(_values(values))
        steps.append({"action": action, "params": dict(params)})
    return listed | {name: {"about": "", "steps": steps}}


def _folders(app: SamApp, args: argparse.Namespace, listed: list[Any]) -> list[Any]:
    from sam.pc_control.policy import Protected, plain_path, same
    from sam.pc_control.windows import known_folder

    text = str(known_folder(args.path) or args.path)
    if args.change == "add":
        path = check_folder(text, Protected.usual(app.paths.root))
    else:
        path = plain_path(text)
    kept = [item for item in listed if same(item["path"]) != same(path)]
    if args.change == "remove" and len(kept) == len(listed):
        raise PCControlError(f"{path} is not on the list.")
    return kept + ([{"path": str(path), "access": args.access}] if args.change == "add" else [])


def _history(app: SamApp, limit: int) -> dict[str, Any]:
    audit = _pc(app).engine.audit
    problem = audit.problem()
    hidden = ("previous", "hash", "plan")
    entries = [{k: v for k, v in e.items() if k not in hidden} for e in audit.entries(limit)]
    return {"ok": problem is None, "log_is_complete": problem or "yes", "entries": entries}


def _explain(app: SamApp, path: str, task: str) -> dict[str, Any]:
    result = _do(app, "files.read", {"path": path}, plan_only=False)
    if not result["ok"]:
        return result
    engine = app.conversation
    if engine is None:
        raise PCControlError("Conversation is turned off, so there is no AI model to ask.")
    with engine.describe(_TASKS[task], result["data"]) as reply:
        for piece in reply:
            print(piece, end="", flush=True)
    print()
    return {"ok": True, "model": reply.model, "note": "Written by an AI model. Please check it."}


def _split(line: str) -> list[str]:
    """Split a typed line like a terminal does. Backslashes in paths stay."""
    from sam.pc_control.commands import split_words

    return split_words(line)


def handle_chat_line(app: SamApp, line: str) -> None:
    """Run `/pc …` in `sam chat`, or one line of `sam pc shell`."""
    try:
        words = _split(line)
        if not words or words == ["actions"]:
            _notice(_describe_actions(app))
            return
        if words[0] == "workflow":
            name = words[1] if len(words) > 1 else None
            result = _workflow(app, name, _values(words[2:]), plan_only=False)
        else:
            result = _do(app, words[0], _values(words[1:]), plan_only=False)
    except PCControlError as exc:
        _notice(str(exc))
        return
    _print_result(result)


def _print_result(result: dict[str, Any]) -> None:
    print(result.get("message") or json.dumps(result, indent=2, ensure_ascii=False))
    data = result.get("data")
    if isinstance(data, str):
        print(data)
    elif data is not None:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    if result.get("verification") and result.get("status") not in (None, "declined"):
        _notice(f"[{result['status']}] {result['verification']}")


def _describe_actions(app: SamApp) -> str:
    lines = []
    for action in sorted(_pc(app).engine.actions.values(), key=lambda a: a.id):
        takes = " ".join(f"{name}=…" for name in action.params)
        lines.append(f"{action.id} {takes}\n    {action.about}")
    return "\n".join(lines)


def _shell(app: SamApp) -> dict[str, Any]:
    if not sys.stdin.isatty():
        raise PCControlError("The shell needs a terminal.")
    _notice("Type an action such as: browser.open url=wikipedia.org   'actions' lists all, "
            "'quit' ends.")  # fmt: skip
    while True:
        try:
            line = input("pc> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if line in ("quit", "exit"):
            break
        if line:
            handle_chat_line(app, line)
    return {"ok": True}


def handle_pc_command(app: SamApp, args: argparse.Namespace, *, emit: EmitFn) -> int:
    """Run `sam pc`."""
    app.start()
    command, as_json = args.pc_command or "status", bool(args.as_json)
    try:
        if command == "status":
            payload = {"ok": True} | app.pc_status()
        elif command == "actions":
            if not as_json:
                print(_describe_actions(app))
                return 0
            payload = {"ok": True, "actions": {
                a.id: {"about": a.about, "permission": a.permission, "takes": dict(a.params)}
                for a in _pc(app).engine.actions.values()
            }}  # fmt: skip
        elif command == "do":
            payload = _do(app, args.action, _values(args.values), plan_only=args.plan)
            if payload["ok"] and app.pc_control and app.pc_control.browser.is_open and (
                sys.stdin.isatty()
            ):  # fmt: skip
                input("Press Enter to close SAM's browser window. ")
        elif command == "workflow":
            payload = _workflow(app, args.name, _values(args.values), plan_only=args.plan)
        elif command == "history":
            payload = _history(app, args.limit)
        elif command == "explain":
            payload = _explain(app, args.path, args.task)
        elif command == "shell":
            payload = _shell(app)
        else:
            payload = _change(app, args)
        if command == "do" and not as_json:
            _print_result(payload)
        else:
            emit(payload, as_json=as_json, title="SAM PC Control")
        return 0 if payload["ok"] else 1
    finally:
        app.shutdown()
