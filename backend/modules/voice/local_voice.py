"""Local female neural speech. No network calls or automatic model downloads."""
import io
import re
import threading
from pathlib import Path
from functools import lru_cache

_lock = threading.Lock()
_engine = None
MODEL_DIR = Path(__file__).resolve().parents[2] / 'models' / 'kokoro'


@lru_cache(maxsize=512)
def _phonemize(part, language):
    return _engine.tokenizer.phonemize(part, language)


def warmup():
    """Prime local model and both phonemizers without playing any sound."""
    synthesize('नमस्ते, मैं नोवा हूँ। Hello, I am ready.')


def synthesize(text):
    global _engine
    import soundfile as sf
    with _lock:
        if _engine is None:
            from modules.system.local_compute import LocalSession
            from kokoro_onnx import Kokoro
            session = LocalSession(MODEL_DIR / 'kokoro-v1.0.onnx', 'voice')
            _engine = Kokoro.from_session(session, str(MODEL_DIR / 'voices-v1.0.bin'))
        from modules.hinglish_speech import speech_runs
        runs = speech_runs(text[:800])
        hindi = any(language == 'hi' for language, _ in runs)
        # Keep Nova's identity stable across sentences and language switches.
        voice, language = 'hf_alpha', ('hi' if hindi else 'en-us')
        # Pronounce each language correctly, but synthesize together in one voice.
        # Switching audio voices per word makes code-switching sound disjointed.
        phonemes = ' '.join(_phonemize(part, lang)
                            for lang, part in runs if part.strip())
        samples, rate = _engine.create(phonemes, voice=voice, speed=1.0,
                                      lang=language, is_phonemes=True)
        if len(samples) == 0:
            raise RuntimeError('Local voice returned no audio')
        output = io.BytesIO()
        sf.write(output, samples, rate, format='WAV', subtype='PCM_16')
        return output.getvalue(), voice
