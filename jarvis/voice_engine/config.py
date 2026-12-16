
VOICE_CONFIG = {
    "default_language": "ru",

    "supported_languages": ["ru", "en"],

    "stt": {
        "active_model": "faster_whisper",
        "device": "cpu",
        "compute_type": "int8",
        "model_size": "small"
    },

    "tts": {
        "active_model": "silero",
        "default_voice": "male",
        "sample_rate": 48000,
        "speed": 1.0
    },

    "audio": {
        "sample_rate": 16000,
        "channels": 1,
        "silence_duration": 1.0,
        "max_recording_duration": 15
    },

    "offline_mode": True
}
