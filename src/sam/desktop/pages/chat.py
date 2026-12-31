"""Talking to SAM by typing. What she hears and says aloud appears here as well."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

from sam.conversation.engine import MAX_MESSAGE_CHARS
from sam.desktop.pages.base import Page, text_box
from sam.desktop.service import Event, for_window

_KEPT_LINES = 2000
_SHOWN_CHARS = 1500  # Of one message of the user. A pasted text can be very long.


class ChatPage(Page):
    title = "Chat"

    def __init__(self, parent: tk.Misc, window: Any) -> None:
        super().__init__(parent, window)
        self._canvas.pack_forget()  # This page has its own scrolling part.
        self._bar.pack_forget()
        px, c = self.theme.px, self.theme.colors
        self._lines: list[tuple[str, str]] = []
        self._answer = ""
        self._prepared = False
        self._open = 0  # Answers that have not come to their end yet.
        self._old = 0  # How many of them belong to a conversation that is over.
        self._leaving = 0  # Conversations that were left, and what was said there still comes in.
        self._asks = False  # Whether SAM waits for a yes or no.
        self._send_next = False  # Send was pressed while an old answer was still ending.

        top = ttk.Frame(self, padding=(px(36), px(22), px(24), px(8)))
        top.pack(side="top", fill="x")
        ttk.Label(top, text="Chat", style="Title.TLabel").pack(side="left")
        ttk.Button(top, text="New conversation", command=self._new).pack(side="right")

        low = ttk.Frame(self, padding=(px(36), px(8), px(24), px(18)))
        low.pack(side="bottom", fill="x")
        self._hint = ttk.Label(
            low, style="Quiet.TLabel",
            text="Enter sends, Shift+Enter starts a new line. The conversation is not saved.",
        )  # fmt: skip
        self._hint.pack(side="bottom", anchor="w", pady=(px(6), 0))
        self._send = ttk.Button(low, text="Send", style="Main.TButton", command=self._press)
        self._send.pack(side="right", anchor="s", padx=(px(10), 0))
        self._input = text_box(low, window, 3, width=20)
        self._input.pack(side="left", fill="x", expand=True)
        self._input.bind("<Return>", self._enter)
        self._input.bind("<Key>", self._typing, add=True)

        self._ask = ttk.Frame(self, padding=(px(36), 0, px(24), 0))
        ttk.Button(
            self._ask, text="Yes, do it", style="Main.TButton", command=lambda: self._say("yes")
        ).pack(side="left")
        ttk.Button(self._ask, text="No", command=lambda: self._say("no")).pack(
            side="left", padx=px(8)
        )

        middle = ttk.Frame(self, padding=(px(24), 0, px(12), 0))
        middle.pack(fill="both", expand=True)
        self._text = tk.Text(
            middle, wrap="word", state="disabled", relief="flat", font=self.theme.body,
            background=c.page, foreground=c.text, borderwidth=0, highlightthickness=0,
            padx=px(12), pady=px(6), spacing2=px(2), cursor="arrow", width=20, height=4,
            selectbackground=c.accent, selectforeground=c.on_accent,
        )  # fmt: skip
        bar = ttk.Scrollbar(middle, orient="vertical", command=self._text.yview)
        self._text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self._text.pack(side="left", fill="both", expand=True)
        self._text.tag_configure(
            "you", background=c.button, lmargin1=px(90), lmargin2=px(90), rmargin=px(8),
            spacing1=px(9), spacing3=px(9), lmargincolor=c.page, rmargincolor=c.page,
        )  # fmt: skip
        self._text.tag_configure("sam", rmargin=px(90), spacing1=px(9), spacing3=px(9))
        self._text.tag_configure(
            "note", foreground=c.quiet, font=self.theme.small, spacing1=px(6), spacing3=px(6)
        )
        self._write("note", "Write in Hindi, English, or Hinglish. SAM answers the same way.")

    def scroll(self, steps: int) -> None:
        self._text.yview_scroll(steps, "units")

    def reveal(self, widget: tk.Misc) -> None:
        pass  # Everything on this page is always in view.

    def on_show(self) -> None:
        self._input.focus_set()
        self._text.see("end")

    def refresh(self) -> None:
        pass

    # Writing

    def _write(self, who: str, text: str) -> None:
        self._lines.append((who, text))
        del self._lines[:-_KEPT_LINES]
        self._put(who, text + "\n")

    def _write_above(self, who: str, text: str) -> None:
        """Write a whole line. While an answer is being written, it comes before that one."""
        if self._open == self._old:
            self._write(who, text)
            return
        self._lines.append((who, text))
        self._text.mark_gravity("answer", "right")  # The mark moves on with the new line.
        self._put(who, text + "\n", "answer")
        self._text.mark_gravity("answer", "left")

    def _put(self, who: str, text: str, where: str = "end") -> None:
        at_end = self._text.yview()[1] > 0.98
        self._text.configure(state="normal")
        self._text.insert(where, text, who)
        self._text.configure(state="disabled")
        if at_end or who == "you":
            self._text.see("end")

    def saved(self) -> Any:
        typed = self._input.get("1.0", "end").rstrip("\n")
        state = (self._open, self._old, self._leaving, self._asks, self._send_next)
        return self._lines, typed, self._answer, state

    def restore(self, kept: Any) -> None:
        lines, typed, self._answer, state = kept
        self._open, self._old, self._leaving, asks, self._send_next = state
        for who, text in lines[1:]:
            self._write(who, text)
        if self._open > self._old:
            self._mark_answer()
            self._put("sam", self._answer)
            self._send.configure(text="Stop")
        self._input.insert("1.0", typed)
        self._show_ask(asks)

    # Asking

    def _typing(self, event: Any) -> None:
        if not self._prepared and event.char and self.window.ready:
            self._prepared = True
            self.window.run(self.service.prepare_model)

    def _enter(self, event: Any) -> str | None:
        if event.state & 0x1:  # Shift
            return None
        if not self.service.is_answering or self._ends_old:
            self._press()
        return "break"

    @property
    def _ends_old(self) -> bool:
        """Whether only an answer of the last conversation is still coming to its end."""
        return self._old > 0 and self._open == self._old

    def _press(self) -> None:
        if self._ends_old:
            if self._input.get("1.0", "end").strip():
                self._send_next = True
                self.window.notice("SAM is ending her last answer. Then she gets your message.")
            return
        if self.service.is_answering:
            self.service.stop_answer()
            return
        text = self._input.get("1.0", "end").strip()
        if len(text) > MAX_MESSAGE_CHARS:
            self.window.notice(
                f"This message has {len(text):,} characters. SAM can read {MAX_MESSAGE_CHARS:,} at "
                "once, so please send it in parts."
            )
        elif text and self.window.ready:
            self._input.delete("1.0", "end")
            self._say(text)

    def _say(self, text: str) -> None:
        if self.service.is_answering:
            return
        self._show_ask(False)
        more = len(text) - _SHOWN_CHARS
        self._write("you", f"{text[:_SHOWN_CHARS]} … ({more:,} more)" if more > 0 else text)
        self._answer = ""
        self._mark_answer()
        self._open += 1
        self.service.send(text)
        self._send.configure(text="Stop")

    def _show_ask(self, asks: bool) -> None:
        self._asks = asks
        if asks:
            self._ask.pack(side="bottom", fill="x", after=self._hint.master)
        else:
            self._ask.pack_forget()

    def _mark_answer(self) -> None:
        self._text.mark_set("answer", "end-1c")
        self._text.mark_gravity("answer", "left")

    def _new(self) -> None:
        self._show_ask(False)
        self._leaving += 1
        self._send_next = False
        self.service.new_conversation()
        self._old, self._answer = self._open, ""  # What still comes of them is not shown.
        self._send.configure(text="Send")
        self._lines.clear()
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        self._text.configure(state="disabled")
        self._write("note", "A new conversation. SAM has forgotten the last one.")
        self._prepared = False

    def on_event(self, event: Event) -> None:
        if event.kind == "fresh":
            self._leaving = max(0, self._leaving - 1)
        elif event.kind in ("heard", "said") and self._leaving:
            return  # Said before the new conversation began.
        elif event.kind == "heard":
            self._write_above("you", event.text)
        elif event.kind == "said":
            self._write_above("sam", event.text)
        elif self._old:  # Answers come one after the other, so this is still an old one.
            if event.kind == "answered":
                self._open, self._old = self._open - 1, self._old - 1
                if self._send_next and not self._old:
                    self._send_next = False
                    self._press()
        elif event.kind == "piece":
            self._answer += event.text
            self._put("sam", event.text)
        elif event.kind == "answered":
            self._open = max(0, self._open - 1)
            self._finish(event)

    def _finish(self, event: Event) -> None:
        self._prepared = False
        self._send.configure(text="Send")
        if self._answer:
            # Written again as a whole: a command name may have come in two pieces.
            self._text.configure(state="normal")
            self._text.delete("answer", "end-1c")
            self._text.configure(state="disabled")
            self._write("sam", for_window(self._answer).strip())
        self._answer = ""
        if event.text:
            self._write("note", event.text)
        self._show_ask(bool(event.data))
        self._text.see("end")
