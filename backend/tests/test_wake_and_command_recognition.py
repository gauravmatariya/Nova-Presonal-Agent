"""Wake engine, Vosk model preloading, mixed Hinglish ASR, and US-accent repair tests."""
import glob
import os
import wave
from pathlib import Path
from unittest.mock import patch

import pytest

from modules import wake_engine as wake
from modules.voice.command_recognition import CommandRecognizer, choose


def test_preload_models_is_idempotent():
    status1 = wake.preload_models()
    status2 = wake.preload_models()
    assert status1["english"] is True
    assert status2 == status1


@pytest.mark.parametrize("raw,expected", [
    ("nova blue tooth on carol", "nova Bluetooth on karo"),
    ("nova blue tooth on kara", "nova Bluetooth on karo"),
    ("nova blue tooth on giro", "nova Bluetooth on karo"),
    ("wi fi off kero", "Wi-Fi off karo"),
    ("bluetooth on mat carol", "Bluetooth on mat karo"),
    ("bluetooth on hai kya", "Bluetooth on hai kya"),
    ("is bluetooth on", "is Bluetooth on"),
    ("is bluetooth on?", "is Bluetooth on?"),
    ("why is bluetooth on", "why is Bluetooth on"),
    ("play carol", "play carol"),
    ("carol singing competition", "carol singing competition"),
])
def test_us_karo_context_repair_preserves_questions_negation_and_names(raw, expected):
    assert choose(raw, "") == expected


def test_hindi_na_negation_and_november_filler_guards():
    assert choose("bluetooth on", "ब्लूटूथ ऑन ना करो") == "Bluetooth on na karo"
    assert choose("bluetooth on", "ब्लूटूथ ऑन मत करो") == "Bluetooth on mat karo"
    assert choose("wifi off", "वाईफ़ाई बंद नहीं करो") == "WiFi band nahi karo"
    # Weak Hindi copula fillers hallucinated over English nouns must not win when en_conf is higher.
    assert choose("november", "नवीन रहे हैं", en_conf=0.78, hi_conf=0.58) == "november"
    assert choose("never", "रहे हैं", en_conf=0.95, hi_conf=0.50) == "never"


def test_format_live_transcript_and_casing():
    assert wake.format_live_transcript("know va blue tooth on karo") == "Nova Bluetooth on karo"
    assert wake.format_live_transcript("wi fi band karo") == "Wi-Fi band karo"


def test_real_wav_us_bluetooth_and_non_wake_samples():
    sample_dir = Path(__file__).resolve().parents[2] / "scratch" / "ship" / "wake-samples"
    if not sample_dir.is_dir():
        pytest.skip("Wake WAV fixtures not present")
    engine = wake.get_wake_engine()
    if not engine.is_ready:
        pytest.skip("Offline Vosk English model unavailable")

    bluetooth_wavs = sorted(glob.glob(str(sample_dir / "*Nova bluetooth on karo.wav")))
    assert bluetooth_wavs, "Expected US SAPI Nova bluetooth on karo WAV fixtures"
    for wav_path in bluetooth_wavs:
        with wave.open(wav_path, "rb") as wf:
            pcm = wf.readframes(wf.getnframes())
        rec = CommandRecognizer(engine.model)
        for idx in range(0, len(pcm), 4000):
            rec.feed(pcm[idx:idx + 4000])
        assert rec.finish() == "nova Bluetooth on karo", f"Failed for {os.path.basename(wav_path)}"

    nov_wavs = sorted(glob.glob(str(sample_dir / "*November.wav")))
    for wav_path in nov_wavs:
        with wave.open(wav_path, "rb") as wf:
            pcm = wf.readframes(wf.getnframes())
        rec = CommandRecognizer(engine.model)
        for idx in range(0, len(pcm), 4000):
            rec.feed(pcm[idx:idx + 4000])
        assert rec.finish().lower() == "november"
