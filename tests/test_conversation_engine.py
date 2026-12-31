"""V6.1, V6.3, V6.4, and V6.8: the engine, its context, follow-ups, limits, and failures."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

import pytest

from conversation_fakes import SECRET, FakeModel
from sam.conversation import ConversationEngine, EngineSettings
from sam.conversation.errors import (
    ConversationError,
    ConversationInputError,
    ModelError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from sam.conversation.interfaces import Cancellation, ChatModel, Message
from sam.conversation.session import MAX_STORED, Session, estimate_tokens
from sam.personality.loader import PersonalityLoader

CONSTITUTION = PersonalityLoader().load()


def _engine(*models: FakeModel, **settings: Any) -> ConversationEngine:
    return ConversationEngine(models, CONSTITUTION, settings=EngineSettings(**settings))


def _say(engine: ConversationEngine, session: Session, text: str, **options: Any) -> str:
    with engine.ask(session, text, **options) as reply:
        return "".join(reply)


# Messages and answers


def test_an_answer_uses_what_was_said_before() -> None:
    model = FakeModel("Binary search halves a sorted list.", "Take 1, 3, 5.")
    engine = _engine(model)
    session = engine.new_session()
    assert _say(engine, session, "Explain binary search.") == "Binary search halves a sorted list."
    assert _say(engine, session, "Give an example.") == "Take 1, 3, 5."
    assert model.turns == [
        ("user", "Explain binary search."),
        ("assistant", "Binary search halves a sorted list."),
        ("user", "Give an example."),
    ]
    assert "The conversation is about" not in model.system, "the model can see it itself"


def test_the_fake_model_follows_the_interface() -> None:
    assert isinstance(FakeModel(), ChatModel)


@pytest.mark.parametrize("text", ["", "   ", "\n\t", "?!…", "\x00\x01", None, 5])
def test_messages_without_words_are_refused(text: Any) -> None:
    engine = _engine(FakeModel())
    session = engine.new_session()
    with pytest.raises(ConversationInputError):
        engine.ask(session, text)
    assert session.messages == []


def test_length_limit() -> None:
    model = FakeModel()
    engine = _engine(model)
    session = engine.new_session()
    with pytest.raises(ConversationInputError, match="too long"):
        engine.ask(session, "a" * 8_001)
    _say(engine, session, "b" * 8_000)
    assert model.turns == [("user", "b" * 8_000)]


def test_a_message_that_does_not_fit_the_model_is_refused() -> None:
    model = FakeModel()
    engine = _engine(model, context_tokens=4096)
    session = engine.new_session()
    with pytest.raises(ConversationInputError, match="too long for"), engine.ask(
        session, "क" * 7_000
    ) as reply:
        list(reply)
    assert model.seen == []
    assert session.messages == []


def test_unusual_spaces_stay_spaces() -> None:
    model = FakeModel()
    engine = _engine(model)
    _say(engine, engine.new_session(), "tell\u00a0me a\u2003joke\u2028now")
    assert model.turns == [("user", "tell me a joke now")]


def test_a_topic_whose_question_failed_is_forgotten() -> None:
    engine = _engine(FakeModel(ModelError("broke")))
    session = engine.new_session()
    with pytest.raises(ModelError):
        _say(engine, session, "Explain black holes")
    assert session.topic == ""
    assert "About what?" in _say(engine, session, "Tell me more")


@pytest.mark.parametrize(
    ("first", "then"),
    [
        ("This is my first day at college.", "Tell me more"),
        ("मेरा दोस्त और उसकी बहन आज आए थे", "क्यों?"),
    ],
)
def test_a_follow_up_to_any_answered_message_reaches_the_model(first: str, then: str) -> None:
    model = FakeModel()
    engine = _engine(model)
    session = engine.new_session()
    _say(engine, session, first)
    assert _say(engine, session, then) == "Okay."


def test_a_requested_language_is_used_and_kept() -> None:
    model = FakeModel()
    engine = _engine(model)
    session = engine.new_session()
    hindi, english = "Reply in natural everyday Hindi.", "Reply in natural English."
    for text, expected in (
        ("Explain gravity in Hindi", hindi),  # For this answer only.
        ("What is mass?", english),
        ("Reply in Hindi please", hindi),
        ("What is energy?", hindi),
        ("अंग्रेज़ी में जवाब दो", english),
        ("मुझे चाय पसंद है", english),
    ):
        _say(engine, session, text)
        assert expected in model.system, text
    _say(engine, session, "new conversation")
    _say(engine, session, "मुझे चाय पसंद है")
    assert hindi in model.system


def test_control_characters_do_not_reach_the_model() -> None:
    model = FakeModel()
    engine = _engine(model)
    _say(engine, engine.new_session(), "tell\x1b[31m me\x00 a joke")
    assert model.turns == [("user", "tell[31m me a joke")]


def test_hidden_reasoning_is_never_shown_or_kept() -> None:
    engine = _engine(FakeModel(["<thi", "nk>secret plan</th", "ink>Hel", "lo"]))
    session = engine.new_session()
    assert _say(engine, session, "Tell me a story") == "Hello"
    assert session.messages[-1].text == "Hello"


# Context


def test_sessions_never_share_anything() -> None:
    model = FakeModel()
    engine = _engine(model)
    first, second = engine.new_session(), engine.new_session()
    _say(engine, first, f"My secret is {SECRET}")
    _say(engine, second, "What is the weather like?")
    assert SECRET not in str(model.turns) + model.system
    assert second.topic == "What is the weather like?"


def test_an_idle_conversation_expires() -> None:
    now = [0.0]
    model = FakeModel()
    engine = ConversationEngine(
        [model], CONSTITUTION, settings=EngineSettings(idle_s=60), clock=lambda: now[0]
    )
    session = engine.new_session()
    _say(engine, session, "Explain binary search.")
    now[0] = 60.0
    _say(engine, session, "Explain sorting too.")
    assert len(model.turns) == 3
    now[0] = 121.0
    assert "About what?" in _say(engine, session, "Give an example.")


def test_a_long_conversation_stays_inside_the_limit_and_keeps_the_newest() -> None:
    model = FakeModel("word " * 100)
    engine = _engine(model, context_tokens=2048, max_reply_tokens=200)
    session = engine.new_session()
    for number in range(60):
        _say(engine, session, f"Question number {number} " + "about things " * 20)
    sent = sum(estimate_tokens(m.text) for m in model.seen[-1])
    assert sent <= 2048 - 200
    assert model.turns[0][0] == "user"
    assert model.turns[-1][1].startswith("Question number 59")
    assert len(session.messages) <= MAX_STORED


def test_the_window_joins_turns_and_marks_interrupted_answers() -> None:
    session = Session()
    for message in (
        Message("assistant", "lost start"),
        Message("user", "one"),
        Message("user", "two"),
        Message("assistant", "partly", interrupted=True),
        Message("user", "three"),
    ):
        session.add(message)
    assert [(m.role, m.text) for m in session.window(1000)] == [
        ("user", "one\ntwo"),
        ("assistant", "partly …"),
        ("user", "three"),
    ]
    assert [m.text for m in session.window(0)] == ["three"]


@pytest.mark.parametrize(
    "text", ["new conversation", "Let's start over.", "नई बातचीत", "nayi baat karo"]
)
def test_reset_forgets_the_conversation(text: str) -> None:
    model = FakeModel()
    engine = _engine(model)
    session = engine.new_session()
    _say(engine, session, f"Remembering {SECRET} is easy")
    _say(engine, session, text)
    assert SECRET not in str([m.text for m in session.messages]) + session.topic
    assert len(model.seen) == 1
    _say(engine, session, "Give an example.")
    assert len(model.seen) == 1  # There is nothing to give an example of any more.


# Follow-ups


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("Give an example.", "About what?"),
        ("ek example do", "Kis baare mein?"),
        ("इसका उदाहरण दो", "किस बारे में?"),
        ("why?", "About what?"),
    ],
)
def test_a_follow_up_to_nothing_asks_back_without_a_model(text: str, answer: str) -> None:
    model = FakeModel()
    engine = _engine(model)
    session = engine.new_session()
    assert _say(engine, session, text).startswith(answer)
    assert model.seen == []


def test_the_topic_survives_follow_ups_and_changes_with_a_new_one() -> None:
    model = FakeModel()
    engine = _engine(model)
    session = engine.new_session()
    for text in ("Compare Python and Java.", "Which is faster?", "why?", "Iska ek example do"):
        _say(engine, session, text)
        assert session.topic == "Compare Python and Java."
    _say(engine, session, "Tell me a joke about cats")
    assert "The conversation is about" not in model.system
    _say(engine, session, "another example")
    assert session.topic == "Tell me a joke about cats"


def test_the_topic_is_named_once_its_message_no_longer_fits() -> None:
    model = FakeModel("word " * 250)
    engine = _engine(model, context_tokens=2048, max_reply_tokens=200)
    session = engine.new_session()
    _say(engine, session, "Compare Python and Java.")
    for _ in range(6):
        _say(engine, session, "Give another example")
    assert "Compare Python" not in str(model.turns)
    assert "The conversation is about: Compare Python and Java." in model.system


# Stopping and limits


def test_a_new_message_stops_the_previous_answer() -> None:
    model = FakeModel(["First ", "never sent"], "Second")
    model.hold = threading.Event()
    engine = _engine(model)
    session = engine.new_session()
    old = engine.ask(session, "Tell me a long story")
    pieces = iter(old)
    assert next(pieces) == "First "
    assert model.waiting.wait(5)
    model.hold = None
    assert _say(engine, session, "Tell me a joke instead") == "Second"
    assert old.cancelled
    assert list(pieces) == []
    assert [(m.text, m.interrupted) for m in session.messages] == [
        ("Tell me a long story", False),
        ("First ".strip(), True),
        ("Tell me a joke instead", False),
        ("Second", False),
    ]


def test_only_what_was_heard_is_kept() -> None:
    engine = _engine(FakeModel("One. Two. Three."))
    session = engine.new_session()
    reply = engine.ask(session, "Count for me please")
    assert list(reply.sentences()) == ["One.", "Two.", "Three."]
    reply.close(heard="One.")
    reply.close(heard="ignored")
    assert session.messages[-1] == Message("assistant", "One.", interrupted=True)


def test_a_question_that_was_given_up_is_not_mixed_with_the_next_one() -> None:
    model = FakeModel("Hello there")
    engine = _engine(model)
    session = engine.new_session()
    engine.ask(session, "Tell me a story").close(heard="")
    _say(engine, session, "Tell me a joke")
    assert model.turns == [
        ("user", "Tell me a story"),
        ("assistant", "…"),
        ("user", "Tell me a joke"),
    ]


def test_stop_answer_works_from_another_thread() -> None:
    model = FakeModel(["a", "b"])
    model.hold = threading.Event()
    engine = _engine(model)
    session = engine.new_session()
    stopper = threading.Thread(target=lambda: (model.waiting.wait(5), engine.stop_answer()))
    stopper.start()
    started = time.monotonic()
    assert _say(engine, session, "Tell me a story") == "a"
    stopper.join()
    assert time.monotonic() - started < 2


@pytest.mark.parametrize("pieces", [[], ["Hello"]])
def test_a_silent_model_times_out(pieces: list[str]) -> None:
    model = FakeModel([*pieces, "x"])
    model.hold = threading.Event()
    if not pieces:
        model.answers = [["", "x"]]
    engine = _engine(model, first_wait_s=0.2, next_wait_s=0.2)
    session = engine.new_session()
    reply = engine.ask(session, "Tell me a story")
    with pytest.raises(ModelTimeoutError), reply:
        list(reply)
    assert [m.text for m in session.messages] == (["Tell me a story", "Hello"] if pieces else [])
    assert model.ended == 1  # The model was told to stop working.


# Failures and fallback


def test_the_next_model_answers_if_the_first_is_not_available() -> None:
    broken = FakeModel(ModelUnavailableError("Not running."), name="a")
    good = FakeModel("Hi!", name="b")
    engine = _engine(broken, good)
    with engine.ask(engine.new_session(), "Tell me a joke") as reply:
        assert "".join(reply) == "Hi!"
    assert reply.model == "b"


def test_no_model_takes_over_in_the_middle_of_an_answer() -> None:
    broken = FakeModel(["Hel", ModelUnavailableError("gone")], name="a")
    good = FakeModel(name="b")
    engine = _engine(broken, good)
    with pytest.raises(ModelUnavailableError), engine.ask(
        engine.new_session(), "Tell me a joke"
    ) as reply:
        list(reply)
    assert good.seen == []


@pytest.mark.parametrize(
    ("models", "message"),
    [
        ([], "No language model is set up"),
        ([FakeModel(ModelUnavailableError("Not running."))] * 2, r"^Not running\.$"),
        ([FakeModel(ModelError("broke"))], "broke"),
        ([FakeModel("")], "empty answer"),
        ([FakeModel(" \n")], "empty answer"),
        ([FakeModel("<think>long reasoning that was cut")], "empty answer"),
        ([FakeModel(ValueError(SECRET))], r"failed \(ValueError\)"),
    ],
)
def test_failures_are_explained_and_the_question_can_be_asked_again(
    models: list[FakeModel], message: str
) -> None:
    engine = _engine(*models)
    session = engine.new_session()
    with pytest.raises(ModelError, match=message), engine.ask(session, "Tell me a joke") as reply:
        list(reply)
    assert session.messages == []
    engine.models = [FakeModel("Ha!")]
    assert _say(engine, session, "Tell me a joke") == "Ha!"


def test_nothing_private_is_logged_or_shown_by_repr(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    engine = _engine(FakeModel(ValueError(SECRET)), FakeModel(SECRET))
    session = engine.new_session()
    with pytest.raises(ModelError), engine.ask(session, SECRET) as reply:
        list(reply)
    engine.models.pop(0)
    _say(engine, session, SECRET)
    assert SECRET not in caplog.text + repr(session.messages) + repr(reply)


def test_close_stops_everything_and_frees_the_models() -> None:
    model = FakeModel(["a", "b"])
    model.hold = threading.Event()
    engine = _engine(model)
    reply = engine.ask(engine.new_session(), "Tell me a story")
    assert model.waiting.wait(5)
    engine.close()
    assert reply.cancelled
    assert model.unloads == 1
    assert not [t for t in threading.enumerate() if t.name == "sam-reply"]
    with pytest.raises(ConversationError, match="shut down"):
        engine.ask(engine.new_session(), "Tell me a joke")


def test_cancellation_runs_a_late_action_once() -> None:
    calls: list[int] = []
    cancelled = Cancellation()
    assert not cancelled
    cancelled.on_cancel(lambda: calls.append(1))
    cancelled.cancel()
    cancelled.cancel()
    cancelled.on_cancel(lambda: calls.append(2))
    assert calls == [1, 2]
    assert cancelled


def test_problems_lists_every_model() -> None:
    first, second = FakeModel(name="a"), FakeModel(name="b")
    first.trouble = "Not running."
    assert _engine(first, second).problems() == {"a": "Not running.", "b": None}


def test_loading_ahead_never_waits_and_never_starts_after_the_end() -> None:
    checked, go_on = threading.Event(), threading.Event()

    class Slow(FakeModel):
        loads = 0

        def problem(self) -> str | None:
            checked.set()
            go_on.wait(5)
            return None

        def prepare(self) -> None:
            self.loads += 1

    model = Slow()
    engine = ConversationEngine([model], CONSTITUTION)
    engine.prepare()  # Returns while the check still runs.
    assert checked.wait(5)
    go_on.set()
    engine.close()
    before = model.loads
    engine.prepare()
    time.sleep(0.1)
    assert model.loads == before == 1


# With a real model


def test_the_newest_message_repeats_the_language_and_nothing_else_does() -> None:
    model = FakeModel()
    engine = _engine(model)
    session = engine.new_session()
    _say(engine, session, "mera laptop slow kyun hai?")
    _say(engine, session, "Explain binary search")
    texts = [m.text for m in model.seen[-1]]
    assert texts[1] == "mera laptop slow kyun hai?", "the conversation itself stays as it was"
    assert texts[-1] == "Explain binary search\n\n(Reply in natural English.)"
    assert session.messages[-2].text == "Explain binary search"


def test_spoken_hindi_is_asked_for_in_the_script_that_the_voice_can_read() -> None:
    model = FakeModel()
    engine = _engine(model)
    for text in ("mera laptop slow kyun hai?", "मुझे चाय पसंद है"):
        with engine.ask(engine.new_session(), text, spoken=True) as reply:
            list(reply)
        assert "Write every Hindi word in Devanagari" in model.seen[-1][-1].text


def _wait_for(condition: Any) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.005)


def test_warming_up_reads_the_conversation_but_leaves_no_trace() -> None:
    model = FakeModel()
    engine = _engine(model)
    session = engine.new_session()
    _say(engine, session, "Tell me a joke")
    before = list(session.messages)
    engine.warm_up(session)
    _wait_for(lambda: len(model.seen) == 2 and model.ended == 2)
    assert model.limits[-1].max_tokens == 1
    assert ("user", "Tell me a joke") in model.turns
    assert session.messages == before


def test_warming_up_never_waits_and_never_disturbs() -> None:
    class Slow(FakeModel):
        go_on = threading.Event()

        def problem(self) -> str | None:
            self.go_on.wait(5)
            return self.trouble

    model = Slow(ModelError("broke"))
    engine = _engine(model)
    started = time.monotonic()
    for _ in range(3):
        engine.warm_up(engine.new_session())
    assert time.monotonic() - started < 1
    model.go_on.set()
    _wait_for(lambda: model.ended == 1)
    model.trouble = "Not installed."
    engine.warm_up(engine.new_session())
    engine.close()
    engine.warm_up(engine.new_session())
    assert model.ended == 1


def test_closing_waits_for_the_warm_up_before_it_frees_the_model() -> None:
    order: list[str] = []

    class Recording(FakeModel):
        def stream(self, *args: Any) -> Any:
            try:
                yield from super().stream(*args)
            finally:
                order.append("ended")

        def unload(self) -> None:
            order.append("unloaded")

    model = Recording(["a", "b"])
    model.hold = threading.Event()
    engine = _engine(model)
    engine.warm_up(engine.new_session())
    assert model.waiting.wait(5)
    engine.close()
    assert order == ["ended", "unloaded"]


def test_the_first_words_are_spoken_before_the_sentence_is_complete() -> None:
    engine = _engine(FakeModel(["Well my friend, ", "this is a long story, ", "really. Yes."]))
    with engine.ask(engine.new_session(), "Tell me a story", spoken=True) as reply:
        assert list(reply.sentences()) == [
            "Well my friend,", "this is a long story, really.", "Yes."
        ]  # fmt: skip


@pytest.mark.parametrize(
    ("first", "turns", "style"),
    [("Reply in Hindi please", 1, "mirror"), ("Hello SAM", 1, "hinglish"),
     ("Tell me about the sea", 25, "mirror")],
)  # fmt: skip
def test_the_warm_up_reads_what_the_next_request_begins_with(
    first: str, turns: int, style: str
) -> None:
    model = FakeModel("word " * 60)
    engine = _engine(model)
    engine.settings.style["language_mix"] = style
    session = engine.new_session()
    for text in [first, *["And what else is there?"] * (turns - 1)]:
        with engine.ask(session, text, spoken=True) as reply:
            list(reply)
    count = len(model.seen)
    engine.warm_up(session)
    _wait_for(lambda: len(model.seen) > count and model.ended > count)
    with engine.ask(session, "What is energy?", spoken=True) as reply:
        list(reply)
    warm, real = model.seen[-2], model.seen[-1]
    clock = "It is "  # The minute may change between the two.
    assert warm[0].text.split(clock)[0] == real[0].text.split(clock)[0]
    assert warm[0].text.splitlines()[-1] == real[0].text.splitlines()[-1]
    assert [m.text for m in warm[1:4]] == [m.text for m in real[1:4]] or turns == 1


def test_a_request_ends_the_warm_up() -> None:
    model = FakeModel(["a", "b"])
    model.hold = threading.Event()
    engine = _engine(model)
    session = engine.new_session()
    engine.warm_up(session)
    assert model.waiting.wait(5)
    started = time.monotonic()
    with engine.ask(session, "Tell me a joke") as reply:
        assert model.hold.wait(1), "cancelled at once"
        list(reply)
    assert time.monotonic() - started < 2


class _Loadable(FakeModel):
    """A model in a process of its own, as far as the engine sees it."""

    is_loaded = False
    installed = True

    fits = True

    def can_start(self) -> bool:
        return self.installed

    def fits_after(self, _others: Any) -> bool:
        return self.fits

    def release(self) -> bool:
        self.is_loaded = False
        return True

    def stream(self, *args: Any) -> Any:
        self.is_loaded = True
        return super().stream(*args)


def test_a_model_makes_room_for_another_one() -> None:
    """A model for pictures that is still loaded must not keep the chat model out."""
    chat, sight = _Loadable("Hi."), _Loadable("A cat.")
    engine = _engine(chat, sight)
    sight.is_loaded = True
    chat.installed = False
    engine._make_room(chat)
    assert sight.is_loaded, "Nothing was gained by freeing it"
    chat.installed, chat.fits = True, False
    engine._make_room(chat)
    assert sight.is_loaded, "It goes on answering, because the other one is too big"
    chat.fits = True
    engine._make_room(chat)
    assert not sight.is_loaded
    chat.is_loaded = sight.is_loaded = True
    engine._make_room(chat)
    assert sight.is_loaded, "Both fit already"
