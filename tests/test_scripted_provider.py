"""Typed input must travel the same path as speech, not go around it."""

from __future__ import annotations

from app.providers import build_providers
from core.models.enums import Language
from services.stt.scripted_provider import ScriptedSpeechToTextProvider
from services.stt.whisper_provider import WhisperSpeechToTextProvider
from tests.fake_audio import silence
from tests.fake_whisper import FakeModel, FakePool, FakeSegment, speech_frame


def scripted(language: Language, model: FakeModel | None = None) -> ScriptedSpeechToTextProvider:
    """A scripted provider wrapping a fake recognizer."""
    return ScriptedSpeechToTextProvider(
        language, WhisperSpeechToTextProvider(language, FakePool(model))
    )


async def test_typed_text_is_returned_instead_of_recognition() -> None:
    model = FakeModel([FakeSegment("what the microphone heard")])
    provider = scripted(Language.RU, model)
    provider.push("что я напечатал")

    chunks = [chunk async for chunk in provider.transcribe(speech_frame())]

    assert chunks[-1].text == "что я напечатал"
    assert not model.calls, "typed input must not be sent to the recognizer"


async def test_audio_is_recognized_when_nothing_was_typed() -> None:
    model = FakeModel([FakeSegment("what the microphone heard")])
    provider = scripted(Language.EN, model)

    chunks = [chunk async for chunk in provider.transcribe(speech_frame())]

    assert chunks[-1].text == "what the microphone heard"
    assert model.calls


async def test_typed_phrases_are_consumed_in_order() -> None:
    provider = scripted(Language.RU)
    provider.push("первая")
    provider.push("вторая")

    first = [c async for c in provider.transcribe(speech_frame())][-1]
    second = [c async for c in provider.transcribe(speech_frame())][-1]

    assert (first.text, second.text) == ("первая", "вторая")
    assert provider.pending == 0


async def test_typed_text_streams_word_by_word() -> None:
    provider = scripted(Language.RU)
    provider.push("одно два три")

    chunks = [chunk async for chunk in provider.transcribe(silence(160))]

    assert [c.is_final for c in chunks] == [False, False, True]


async def test_the_wrapper_warms_the_recognizer_up() -> None:
    """Otherwise the model loads during the first phrase and costs it seconds."""
    loaded = False

    class Recorder(WhisperSpeechToTextProvider):
        async def preload(self) -> bool:
            nonlocal loaded
            loaded = True
            return True

    provider = ScriptedSpeechToTextProvider(
        Language.RU, Recorder(Language.RU, FakePool())
    )

    assert await provider.preload() is True
    assert loaded, "preload must reach the wrapped recognizer"


async def test_preload_reaches_providers_through_the_application_set() -> None:
    providers = build_providers(
        recognition=False, translation=False, synthesis=False, chunk_delay=0.0
    )
    assert await providers.preload() is True
