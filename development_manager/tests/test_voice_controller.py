from unittest.mock import MagicMock

import pytest

from jarvis.core.engine import JarvisEngine
from jarvis.voice_engine import controller


@pytest.fixture
def run_voice(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    engine = JarvisEngine()

    audio_path = tmp_path / "test_audio.wav"
    audio_path.write_bytes(b"fake audio")

    def run(command):
        voice = MagicMock()
        audio = MagicMock()

        voice.transcribe.return_value = {
            "text": command,
            "language": "ru",
        }

        audio.record_until_silence.side_effect = [
            str(audio_path),
            KeyboardInterrupt(),
        ]

        monkeypatch.setattr(controller, "VoiceEngine", lambda: voice)
        monkeypatch.setattr(controller, "AudioInput", lambda: audio)

        instance = controller.VoiceController(engine)
        instance.start()

        return instance, voice, audio

    return run


def test_voice_status_command(run_voice):
    instance, voice, audio = run_voice("покажи статус")

    responses = [
        call.args[0]
        for call in voice.speak.call_args_list
    ]

    assert any("J.A.R.V.I.S" in response for response in responses)
    assert instance.running is False
    voice.stop.assert_called_once()


def test_voice_greeting_preserves_arguments(run_voice):
    instance, voice, audio = run_voice("привет Иван")

    responses = [
        call.args[0]
        for call in voice.speak.call_args_list
    ]

    assert any("Иван" in response for response in responses)


def test_voice_echo_tool(run_voice):
    instance, voice, audio = run_voice(
        "инструмент echo hello=world"
    )

    responses = [
        call.args[0]
        for call in voice.speak.call_args_list
    ]

    assert any(
        "echo" in response and "world" in response
        for response in responses
    )


def test_voice_exit_command(run_voice):
    instance, voice, audio = run_voice("выход")

    voice.speak.assert_any_call("Голосовой режим завершён.")
    voice.stop.assert_called_once()
    audio.record_until_silence.assert_called_once()

    assert instance.running is False