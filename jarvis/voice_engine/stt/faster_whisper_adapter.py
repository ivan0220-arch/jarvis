
from faster_whisper import WhisperModel

from jarvis.voice_engine.interfaces import STTInterface


class FasterWhisperAdapter(STTInterface):

    def __init__(
        self,
        model_size="small",
        device="cpu",
        compute_type="int8"
    ):
        self.model = WhisperModel(
            model_size,
            device=device,
            compute_type=compute_type
        )

    
    def transcribe(self, audio_path: str) -> dict:
        segments, info = self.model.transcribe(
            audio_path,
            language="ru",
            beam_size=5,
            best_of=5,
            temperature=0.0,
            vad_filter=False,
            condition_on_previous_text=False
        )

        text = " ".join(
            segment.text.strip()
            for segment in segments
        )

        return {
            "text": text.strip(),
            "language": info.language
        }

