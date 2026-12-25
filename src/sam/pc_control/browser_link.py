"""Drives SAM's own Microsoft Edge window through a private pipe.

The window has a new, empty profile that is deleted afterwards, so it never sees the user's
passwords, cookies, or history. There is no debugging port that another program could use.
Pages outside the allowed websites are stopped before anything is sent to them.
"""

from __future__ import annotations

import json
import os
import shutil

# No shell; the program is Microsoft Edge at the place that Windows names.
import subprocess  # nosec B404
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sam.pc_control.errors import PCControlError, UncertainError
from sam.pc_control.process import environment, stop_tree

if sys.platform != "win32":  # pragma: no cover
    raise ImportError("PC control works on Windows only.")

_ANSWER_S = 15.0
_OPTIONS = (
    "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check", "--disable-sync",
    "--disable-extensions", "--disable-background-networking", "--disable-component-update",
    "--disable-save-password-bubble", "--window-size=1200,850",
)  # fmt: skip


def find_edge() -> Path | None:
    for name in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
        path = Path(os.environ.get(name, ""), "Microsoft", "Edge", "Application", "msedge.exe")
        if path.is_absolute() and path.is_file():
            return path
    return None


class BrowserLink:
    """One browser window. `may_open(url)` decides about every page before it loads."""

    def __init__(
        self, work: Path, may_open: Callable[[str], bool], *, headless: bool = False
    ) -> None:
        self._may_open = may_open
        self._work = work / f"browser-{uuid.uuid4().hex[:8]}"
        self._lock = threading.Lock()
        self._number = 0
        self._answers: dict[int, dict[str, Any]] = {}
        self._news = threading.Condition()
        self.alive = True
        self.sessions: dict[str, str] = {}  # Tab id -> session id, in the order of opening.
        self.current = ""
        self.stopped_urls: list[str] = []
        self.downloads: dict[str, dict[str, Any]] = {}
        self._start(headless)

    def _start(self, headless: bool) -> None:
        import msvcrt

        edge = find_edge()
        if edge is None:
            raise PCControlError("I need Microsoft Edge for this, and did not find it.")
        self._work.mkdir(parents=True)
        browser_reads, self._to = os.pipe()
        self._from, browser_writes = os.pipe()
        handles = [msvcrt.get_osfhandle(browser_reads), msvcrt.get_osfhandle(browser_writes)]
        for handle in handles:
            os.set_handle_inheritable(handle, True)
        info = subprocess.STARTUPINFO(lpAttributeList={"handle_list": handles})
        try:
            self._process = subprocess.Popen(  # noqa: S603  # nosec B603
                [str(edge), *_OPTIONS, f"--remote-debugging-io-pipes={handles[0]},{handles[1]}",
                 f"--user-data-dir={self._work}", *(["--headless"] if headless else []),
                 "about:blank"],
                env=environment(), startupinfo=info, close_fds=True, shell=False,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )  # fmt: skip
        finally:
            os.close(browser_reads)
            os.close(browser_writes)
        self._reader = threading.Thread(target=self._read, name="sam-browser", daemon=True)
        self._reader.start()
        try:
            self.call("Browser.setDownloadBehavior", {"behavior": "deny"}, session="")
            self.call(
                "Target.setAutoAttach",
                {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True,
                 "filter": [{"type": "page"}]},
                session="",
            )  # fmt: skip
            if not self.wait(lambda: bool(self.sessions), 15):
                raise PCControlError("The browser window did not open.")
        except PCControlError:
            self.close()
            raise

    # Talking to the browser

    def _send(self, method: str, params: dict[str, Any], session: str) -> int:
        with self._lock:
            self._number += 1
            message: dict[str, Any] = {"id": self._number, "method": method, "params": params}
            if session:
                message["sessionId"] = session
            data = json.dumps(message).encode() + b"\0"
            try:
                while data:
                    data = data[os.write(self._to, data) :]
            except OSError:
                self.alive = False
            return self._number

    def call(
        self, method: str, params: dict[str, Any] | None = None, *, session: str | None = None
    ) -> dict[str, Any]:
        """Send one request and wait for its answer."""
        where = self.sessions.get(self.current, "") if session is None else session
        number = self._send(method, params or {}, where)
        if not self.wait(lambda: number in self._answers, _ANSWER_S):
            if not self.alive:
                raise PCControlError("The browser window was closed.")
            raise UncertainError("The browser does not answer.")
        with self._news:
            answer = self._answers.pop(number)
        if "error" in answer:
            raise PCControlError(f"The browser refused: {answer['error'].get('message', '')[:120]}")
        return dict(answer.get("result", {}))

    def wait(self, test: Callable[[], bool], seconds: float) -> bool:
        with self._news:
            return self._news.wait_for(lambda: test() or not self.alive, seconds) and test()

    def _read(self) -> None:
        rest = b""
        while True:
            try:
                block = os.read(self._from, 1 << 16)
            except OSError:
                block = b""
            if not block:
                break
            *messages, rest = (rest + block).split(b"\0")
            for raw in messages:
                message = json.loads(raw)
                with self._news:
                    if "id" in message:
                        self._answers[message["id"]] = message
                    else:
                        self._event(message["method"], message["params"], message.get("sessionId"))
                    self._news.notify_all()
        with self._news:
            self.alive = False
            self._news.notify_all()

    def _event(self, method: str, params: dict[str, Any], session: str | None) -> None:
        """Runs on the reading thread, so it only sends and never waits."""
        if method == "Target.attachedToTarget":
            own, tab = params["sessionId"], params["targetInfo"]["targetId"]
            self.sessions[tab] = own
            self.current = tab
            self._send("Page.enable", {}, own)
            only = [{"urlPattern": "*", "resourceType": "Document"}]
            self._send("Fetch.enable", {"patterns": only}, own)
            self._send("Runtime.runIfWaitingForDebugger", {}, own)
        elif method == "Target.detachedFromTarget":
            gone = [t for t, s in self.sessions.items() if s == params["sessionId"]]
            for tab in gone:
                del self.sessions[tab]
                if self.current == tab:
                    self.current = next(reversed(self.sessions), "")
        elif method == "Fetch.requestPaused" and session:
            url, main = params["request"]["url"], params["frameId"] in self.sessions
            if main and not self._may_open(url):
                self.stopped_urls.append(url)
                no = {"requestId": params["requestId"], "errorReason": "BlockedByClient"}
                self._send("Fetch.failRequest", no, session)
            else:
                self._send("Fetch.continueRequest", {"requestId": params["requestId"]}, session)
        elif method == "Browser.downloadWillBegin":
            self.downloads[params["guid"]] = {
                "url": params["url"], "name": params["suggestedFilename"], "state": "inProgress",
            }  # fmt: skip
        elif method == "Browser.downloadProgress" and params["guid"] in self.downloads:
            self.downloads[params["guid"]]["state"] = params["state"]

    # Pages

    def script(self, code: str) -> Any:
        """Run one of SAM's own fixed scripts, out of reach of the scripts of the page."""
        world = self.call("Page.createIsolatedWorld", {"frameId": self.current, "worldName": "sam"})
        answer = self.call(
            "Runtime.evaluate",
            {"expression": code, "contextId": world["executionContextId"], "returnByValue": True},
        )
        if "exceptionDetails" in answer:
            raise PCControlError("The page did not allow that.")
        return answer["result"].get("value")

    def goto(self, url: str) -> None:
        """Open a page and wait until it is there."""
        before = len(self.stopped_urls)
        answer = self.call("Page.navigate", {"url": url})
        if len(self.stopped_urls) > before:
            raise PCControlError("The page leads to a website that you have not allowed.")
        if answer.get("errorText"):
            raise PCControlError(f"The page did not open ({answer['errorText']}).")
        self.wait_loaded()

    def wait_loaded(self, seconds: float = 20.0) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and self.alive:
            try:
                if self.script("document.readyState") == "complete":
                    return True
            except PCControlError:  # The page is just changing.
                if not self.alive:
                    raise
            time.sleep(0.1)
        return False

    def close(self) -> None:
        """Close the window and delete everything it stored."""
        if self.alive:
            self._send("Browser.close", {}, "")
        try:
            self._process.wait(5)
        except subprocess.TimeoutExpired:
            stop_tree(self._process.pid)
        self._reader.join(3)
        self.alive = False
        with self._lock:
            for end in (self._to, self._from):
                try:
                    os.close(end)
                except OSError:
                    continue
        for _ in range(20):
            shutil.rmtree(self._work, ignore_errors=True)
            if not self._work.exists():
                return
            time.sleep(0.1)
