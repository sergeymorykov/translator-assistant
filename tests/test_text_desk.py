"""The text desk: the direction, the provider, the coordinator and the window."""

from __future__ import annotations

import asyncio
from typing import Any, cast

import pytest

from core.event_bus import EventBus
from core.events.text_desk import (
    TextAnalysisRequested,
    TextAnalyzed,
    TextDeskFailed,
    TextTranslated,
    TextTranslationRequested,
)
from core.models.enums import Language
from core.models.text_desk import TextTool
from services.errors import ProviderError, ProviderUnavailableError
from services.text_desk import (
    ClaudeTextDesk,
    MockTextDesk,
    TextDesk,
    TextDeskProvider,
    detect_source,
)
from tests.conftest import Recorder, SignalSpy, record_all

RUSSIAN = "Работа посвящена ускорению реконструкции изображений."
ENGLISH = "The paper is about speeding up image reconstruction."


# -- the SDK, faked --------------------------------------------------------


class FakeReply:
    """What the SDK hands back for a non-streaming request."""

    def __init__(self, text: str) -> None:
        self.content = [type("Block", (), {"text": text})()]


class FakeMessages:
    def __init__(self, text: str, *, error: Exception | None = None, delay: float = 0.0) -> None:
        self._text = text
        self._error = error
        self._delay = delay
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> FakeReply:
        self.calls.append(kwargs)
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return FakeReply(self._text)


class FakeClient:
    def __init__(self, text: str, *, error: Exception | None = None, delay: float = 0.0) -> None:
        self.messages = FakeMessages(text, error=error, delay=delay)
        self.closed = False

    async def close(self) -> None:
        self.closed = True


def desk(
    text: str, *, error: Exception | None = None, review: bool = False
) -> tuple[ClaudeTextDesk, FakeClient]:
    """A desk wired to a fake client, with the checking pass off by default."""
    client = FakeClient(text, error=error)
    return ClaudeTextDesk(client=client, review=review), client


async def until(recorder: Recorder, bus: EventBus, event: type, count: int) -> None:
    async def wait() -> None:
        while recorder.count(event) < count:
            await asyncio.sleep(0.005)
            await bus.drain()

    await asyncio.wait_for(wait(), timeout=10)


# -- which way round -------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (RUSSIAN, Language.RU),
        (ENGLISH, Language.EN),
        ("Мы используем CUDA и OpenMP для backprojection", Language.RU),
        ("We call it асинхронный in Russian", Language.EN),
        ("", Language.EN),
        ("for (int i = 0; i < n; ++i) { sum += a[i]; }", Language.EN),
    ],
)
def test_the_direction_is_read_from_the_text(text: str, expected: Language) -> None:
    """The user pastes and presses one button; nobody picks a language."""
    assert detect_source(text) is expected


# -- the provider ----------------------------------------------------------


def test_the_protocol_is_satisfied() -> None:
    assert isinstance(MockTextDesk(), TextDeskProvider)
    assert isinstance(desk("")[0], TextDeskProvider)


async def test_a_russian_text_comes_back_in_english() -> None:
    provider, client = desk(ENGLISH)

    translated = await provider.translate(RUSSIAN)

    assert translated.text == ENGLISH
    assert translated.source is Language.RU
    assert translated.target is Language.EN
    assert "into English" in str(client.messages.calls[0]["messages"][0]["content"])


async def test_an_english_text_comes_back_in_russian() -> None:
    provider, client = desk(RUSSIAN)

    translated = await provider.translate(ENGLISH)

    assert translated.source is Language.EN
    assert translated.target is Language.RU
    assert "into Russian" in str(client.messages.calls[0]["messages"][0]["content"])


async def test_the_translation_uses_the_academic_prompt() -> None:
    from config.prompts import TEXT_TRANSLATION_PROMPT

    provider, client = desk(ENGLISH)
    await provider.translate(RUSSIAN)

    assert client.messages.calls[0]["system"] == TEXT_TRANSLATION_PROMPT


async def test_the_analysis_asks_for_readable_english() -> None:
    """It is read out loud to somebody who has not seen the text."""
    from config.prompts import TEXT_ANALYSIS_PROMPT

    provider, client = desk("The text is about faster reconstruction.")
    answer = await provider.analyze(RUSSIAN)

    assert answer == "The text is about faster reconstruction."
    system = str(client.messages.calls[0]["system"])
    assert system == TEXT_ANALYSIS_PROMPT
    assert "B1" in system


def test_the_analysis_is_asked_for_as_prose_rather_than_a_list() -> None:
    """It is spoken in one go, and a list read out loud sounds like a list."""
    from config.prompts import TEXT_ANALYSIS_PROMPT

    assert "No list" in TEXT_ANALYSIS_PROMPT
    assert "connected prose" in TEXT_ANALYSIS_PROMPT


def test_the_mock_answers_in_prose_too(qt_app: object) -> None:
    """The window has to be able to show what the real desk produces."""
    analysis = asyncio.run(MockTextDesk().analyze(ENGLISH))

    assert "\n" not in analysis
    assert not analysis.lstrip().startswith("-")


async def test_a_whole_text_is_allowed_to_be_long() -> None:
    """A passage is not an utterance; the utterance limits would truncate it."""
    from config import settings

    provider, client = desk(ENGLISH)
    await provider.translate(RUSSIAN)

    assert client.messages.calls[0]["max_tokens"] == settings.TEXT_DESK_MAX_TOKENS
    assert settings.TEXT_DESK_MAX_TOKENS > settings.TRANSLATION_MAX_TOKENS


# -- checking the draft against the original -------------------------------


async def test_the_draft_is_checked_before_it_is_shown() -> None:
    """Measured on a real article: unchecked drafts invent words and shift meaning."""
    from config.prompts import TEXT_REVISION_PROMPT

    provider, client = desk(ENGLISH, review=True)

    await provider.translate(RUSSIAN)

    assert len(client.messages.calls) == 2
    assert client.messages.calls[1]["system"] == TEXT_REVISION_PROMPT


async def test_the_check_sees_the_original_and_the_draft_together() -> None:
    """It cannot find an invented word without the text that lacks it."""
    provider, client = desk(ENGLISH, review=True)

    await provider.translate(RUSSIAN)

    sent = str(client.messages.calls[1]["messages"][0]["content"])
    assert RUSSIAN in sent
    assert ENGLISH in sent


async def test_a_failed_check_leaves_the_draft_standing() -> None:
    """A translation nobody checked is worth more than an empty field."""

    class FailsOnTheSecondCall(FakeMessages):
        async def create(self, **kwargs: Any) -> FakeReply:
            self.calls.append(kwargs)
            if len(self.calls) > 1:
                raise RuntimeError("connection reset")
            return FakeReply(ENGLISH)

    client = FakeClient("")
    client.messages = FailsOnTheSecondCall("")
    provider = ClaudeTextDesk(client=client, review=True)

    assert (await provider.translate(RUSSIAN)).text == ENGLISH


async def test_the_check_can_be_switched_off() -> None:
    provider, client = desk(ENGLISH, review=False)

    await provider.translate(RUSSIAN)

    assert len(client.messages.calls) == 1


async def test_a_transport_failure_becomes_a_provider_failure() -> None:
    provider, _ = desk("", error=RuntimeError("connection reset"))

    with pytest.raises(ProviderError, match="translation failed"):
        await provider.translate(RUSSIAN)


async def test_an_empty_reply_is_a_failure() -> None:
    provider, _ = desk("   ")

    with pytest.raises(ProviderError, match="returned nothing"):
        await provider.analyze(RUSSIAN)


async def test_an_assistant_persona_is_rejected() -> None:
    """The user copies this out or reads it aloud; a fluent non-answer is invisible."""
    provider, _ = desk("I'm Kiro and I cannot help with that.")

    with pytest.raises(ProviderError, match="assistant"):
        await provider.translate(RUSSIAN)


async def test_a_reply_that_never_arrives_is_given_up_on() -> None:
    client = FakeClient(ENGLISH, delay=1.0)
    provider = ClaudeTextDesk(client=client, deadline=0.05)

    with pytest.raises(ProviderError, match="longer than"):
        await provider.translate(RUSSIAN)


async def test_a_closed_desk_refuses_work() -> None:
    provider, client = desk(ENGLISH)
    await provider.aclose()

    assert client.closed
    with pytest.raises(ProviderUnavailableError):
        await provider.translate(RUSSIAN)


# -- the coordinator -------------------------------------------------------


def running(bus: EventBus, *, provider: TextDeskProvider | None = None, **kwargs: Any) -> TextDesk:
    """A started desk on the mock provider unless told otherwise."""
    instance = TextDesk(bus, provider=provider or MockTextDesk(), **kwargs)
    instance.start()
    return instance


async def test_a_pasted_text_comes_back_translated(bus: EventBus) -> None:
    listener = record_all(bus)
    instance = running(bus)

    bus.publish(TextTranslationRequested(text=RUSSIAN))
    await until(listener, bus, TextTranslated, 1)

    translated = cast(list[TextTranslated], listener.of(TextTranslated))[0]
    assert RUSSIAN in translated.translation.text
    assert translated.translation.target is Language.EN
    instance.stop()


async def test_a_pasted_text_comes_back_analyzed(bus: EventBus) -> None:
    listener = record_all(bus)
    instance = running(bus)

    bus.publish(TextAnalysisRequested(text=ENGLISH))
    await until(listener, bus, TextAnalyzed, 1)

    assert "The author says" in cast(list[TextAnalyzed], listener.of(TextAnalyzed))[0].analysis
    instance.stop()


async def test_the_two_tools_do_not_wait_for_each_other(bus: EventBus) -> None:
    """One column being slow must not freeze the other, nor the meeting."""
    listener = record_all(bus)
    instance = running(bus, provider=MockTextDesk(delay=0.05))

    bus.publish(TextTranslationRequested(text=RUSSIAN))
    bus.publish(TextAnalysisRequested(text=RUSSIAN))
    await until(listener, bus, TextAnalyzed, 1)
    await until(listener, bus, TextTranslated, 1)

    assert listener.count(TextTranslated) == 1
    instance.stop()


async def test_an_empty_text_is_refused_rather_than_sent(bus: EventBus) -> None:
    listener = record_all(bus)
    instance = running(bus)

    bus.publish(TextTranslationRequested(text="   "))
    await until(listener, bus, TextDeskFailed, 1)

    failure = cast(list[TextDeskFailed], listener.of(TextDeskFailed))[0]
    assert failure.tool is TextTool.TRANSLATION
    instance.stop()


async def test_without_an_endpoint_it_says_so(bus: EventBus) -> None:
    """A button that does nothing is worse than one that explains itself."""
    listener = record_all(bus)
    instance = TextDesk(bus, provider=None)
    instance.start()

    bus.publish(TextAnalysisRequested(text=ENGLISH))
    await until(listener, bus, TextDeskFailed, 1)

    failure = cast(list[TextDeskFailed], listener.of(TextDeskFailed))[0]
    assert failure.tool is TextTool.ANALYSIS
    assert ".env" in failure.reason, "the message has to say what to do about it"
    instance.stop()


async def test_a_provider_failure_reaches_the_column_that_waited(bus: EventBus) -> None:
    listener = record_all(bus)
    offline = MockTextDesk(available=False)
    instance = running(bus, provider=offline)

    bus.publish(TextTranslationRequested(text=RUSSIAN))
    await until(listener, bus, TextDeskFailed, 1)

    assert cast(list[TextDeskFailed], listener.of(TextDeskFailed))[0].tool is TextTool.TRANSLATION
    instance.stop()


async def test_too_much_text_is_cut_rather_than_refused(bus: EventBus) -> None:
    listener = record_all(bus)
    provider = MockTextDesk()
    instance = running(bus, provider=provider, max_chars=50)

    bus.publish(TextTranslationRequested(text="слово " * 100))
    await until(listener, bus, TextTranslated, 1)

    assert len(provider.last_text) <= 50
    instance.stop()


async def test_a_second_request_replaces_the_one_being_waited_for(bus: EventBus) -> None:
    """The user pasted something else; the old answer is no longer wanted."""
    listener = record_all(bus)
    instance = running(bus, provider=MockTextDesk(delay=0.05))

    bus.publish(TextTranslationRequested(text=RUSSIAN))
    await bus.drain()
    bus.publish(TextTranslationRequested(text=ENGLISH))
    await until(listener, bus, TextTranslated, 1)
    await asyncio.sleep(0.1)
    await bus.drain()

    translated = cast(list[TextTranslated], listener.of(TextTranslated))
    assert len(translated) == 1
    assert ENGLISH in translated[0].translation.text
    instance.stop()


async def test_stopping_abandons_the_work(bus: EventBus) -> None:
    listener = record_all(bus)
    instance = running(bus, provider=MockTextDesk(delay=0.1))

    bus.publish(TextTranslationRequested(text=RUSSIAN))
    await bus.drain()
    instance.stop()
    await asyncio.sleep(0.15)
    await bus.drain()

    assert listener.count(TextTranslated) == 0


# -- the window ------------------------------------------------------------


def test_the_column_asks_for_the_text_that_was_pasted(qt_app: object) -> None:
    from ui.widgets.text_tool import TextToolColumn

    column = TextToolColumn(
        "Перевод", hint="", action="Перевести", source_label="", result_label=""
    )
    spy = SignalSpy()
    column.submitted.connect(spy)

    column._source.setPlainText(RUSSIAN)
    column._run.click()

    assert spy.last == (RUSSIAN,)
    assert not column._run.isEnabled(), "the wait has to be visible"


def test_an_empty_column_asks_for_nothing(qt_app: object) -> None:
    from ui.widgets.text_tool import TextToolColumn

    column = TextToolColumn(
        "Перевод", hint="", action="Перевести", source_label="", result_label=""
    )
    spy = SignalSpy()
    column.submitted.connect(spy)

    column._run.click()

    assert not spy.calls
    assert column._run.isEnabled()


def test_the_column_shows_the_answer_and_frees_the_button(qt_app: object) -> None:
    from ui.widgets.text_tool import TextToolColumn

    column = TextToolColumn(
        "Перевод", hint="", action="Перевести", source_label="", result_label=""
    )
    column._source.setPlainText(RUSSIAN)
    column._run.click()

    column.show_result(ENGLISH, note="русский → английский")

    assert column.result_text == ENGLISH
    assert column._run.isEnabled()
    assert "английский" in column._state.text()


def test_a_failure_keeps_the_previous_answer(qt_app: object) -> None:
    """Losing a translation to a network blip would punish the wrong person."""
    from ui.widgets.text_tool import TextToolColumn

    column = TextToolColumn(
        "Перевод", hint="", action="Перевести", source_label="", result_label=""
    )
    column.show_result(ENGLISH)

    column.show_failure("the endpoint is not configured")

    assert column.result_text == ENGLISH
    assert "не удалось" in column._state.text()


def test_each_tool_gets_a_window_of_its_own(qt_app: object) -> None:
    """Two jobs wanted at different moments, so two windows and two buttons."""
    from ui.dialogs.text_tool_dialog import TextToolDialog

    translation = TextToolDialog(TextTool.TRANSLATION)
    analysis = TextToolDialog(TextTool.ANALYSIS)

    assert translation.tool is TextTool.TRANSLATION
    assert translation.windowTitle() != analysis.windowTitle()


def test_a_window_shows_what_came_back_for_its_own_tool(qt_app: object) -> None:
    from ui.dialogs.text_tool_dialog import TextToolDialog, describe_direction

    dialog = TextToolDialog(TextTool.TRANSLATION)

    dialog.show_result(ENGLISH, note=describe_direction(Language.RU, Language.EN))

    assert dialog._column.result_text == ENGLISH
    assert "русский → английский" in dialog._column._state.text()


def test_a_window_says_why_it_has_no_answer(qt_app: object) -> None:
    from ui.dialogs.text_tool_dialog import TextToolDialog

    dialog = TextToolDialog(TextTool.ANALYSIS)

    dialog.show_failure("the endpoint is not configured")

    assert "не удалось" in dialog._column._state.text()


def test_the_two_buttons_open_the_two_windows(qt_app: object, bus: EventBus) -> None:
    """One click, one window, and it is the one the button is named after."""
    from ui.event_bridge import EventBridge
    from ui.main_window import MainWindow

    window = MainWindow(bus, EventBridge(bus))
    buttons = window._text_tools.buttons()

    assert len(buttons) == len(TextTool)
    for button in buttons:
        button.click()
    assert all(window._text_tools.window(tool).isVisible() for tool in TextTool)
    for tool in TextTool:
        window._text_tools.window(tool).close()
    window.close()


def test_a_failure_reaches_the_window_that_waited(qt_app: object, bus: EventBus) -> None:
    from ui.event_bridge import EventBridge
    from ui.main_window import MainWindow

    window = MainWindow(bus, EventBridge(bus))
    tools = window._text_tools

    tools.show_failure(TextTool.ANALYSIS, "offline")

    assert "не удалось" in tools.window(TextTool.ANALYSIS)._column._state.text()
    assert "не удалось" not in tools.window(TextTool.TRANSLATION)._column._state.text()
    window.close()


def test_a_missing_key_is_said_at_start_up_rather_than_only_logged(
    qt_app: object, bus: EventBus, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is most of the application, and a build deliberately ships without it."""
    from config import credentials
    from ui import main_window as window_module
    from ui.event_bridge import EventBridge

    monkeypatch.setattr(credentials, "is_configured", lambda: False)
    window = window_module.MainWindow(bus, EventBridge(bus))

    message = window.statusBar().currentMessage()

    assert ".env" in message
    assert "перевод" in message, "what stops working has to be part of it"
    window.close()


def test_a_configured_key_leaves_the_status_bar_to_the_hotkey(
    qt_app: object, bus: EventBus, monkeypatch: pytest.MonkeyPatch
) -> None:
    from config import credentials
    from ui import main_window as window_module
    from ui.event_bridge import EventBridge

    monkeypatch.setattr(credentials, "is_configured", lambda: True)
    window = window_module.MainWindow(bus, EventBridge(bus))

    assert ".env" not in window.statusBar().currentMessage()
    window.close()


def test_the_answer_sits_in_the_middle_of_the_window(qt_app: object, bus: EventBus) -> None:
    """It is read out loud while somebody waits; the eyes should not travel."""
    from PySide6.QtWidgets import QApplication

    from ui.event_bridge import EventBridge
    from ui.main_window import MainWindow

    window = MainWindow(bus, EventBridge(bus))
    window.resize(1400, 800)
    window.show()
    QApplication.processEvents()

    panel = window._answer.geometry()
    assert abs((panel.x() + panel.width() / 2) - window.width() / 2) < 20
    window.close()


async def test_the_bridge_reports_the_translation(bus: EventBus, bridge: Any) -> None:
    from core.models.text_desk import TranslatedText

    spy = SignalSpy()
    bridge.text_desk.translated.connect(spy)

    bus.publish(
        TextTranslated(
            translation=TranslatedText(text=ENGLISH, source=Language.RU, target=Language.EN)
        )
    )
    await bus.drain()

    assert spy.last == (ENGLISH, Language.RU, Language.EN)


async def test_the_bridge_reports_a_failure(bus: EventBus, bridge: Any) -> None:
    spy = SignalSpy()
    bridge.text_desk.failed.connect(spy)

    bus.publish(TextDeskFailed(tool=TextTool.ANALYSIS, reason="offline"))
    await bus.drain()

    assert spy.last == (TextTool.ANALYSIS, "offline")
