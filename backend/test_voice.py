"""
NOVA Voice Test — Pygame Edition
══════════════════════════════════════════════════════════════════
Standalone test script for the ElevenLabs + pygame voice engine.
No mpv, no ffmpeg, no external players needed.

Run from project root:
    python backend/test_voice.py

Or with a custom message:
    python backend/test_voice.py "Haan yaar, main yahan hoon!"
"""

import io
import sys
import time
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("nova.voice_test")

# ══════════════════════════════════════════════════════════════════
# LOCKED CREDENTIALS — DO NOT CHANGE
# ══════════════════════════════════════════════════════════════════

API_KEY  = "sk_9d3355619857b2338c477c869b2f8890bfe930e74e733f12"
VOICE_ID = "1OdiWcH5rqjTEaU7fGu0"
MODEL_ID = "eleven_multilingual_v2"

# Exact VoiceSettings to match your cloned voice preview
STABILITY        = 0.40
SIMILARITY_BOOST = 0.85
STYLE            = 0.30
USE_SPEAKER_BOOST = True

# ══════════════════════════════════════════════════════════════════
# PYGAME INIT
# ══════════════════════════════════════════════════════════════════

def init_pygame():
    """Initialize pygame.mixer once."""
    try:
        import pygame
        pygame.mixer.pre_init(frequency=44100, size=-16, channels=2, buffer=512)
        pygame.mixer.init()
        logger.info("pygame.mixer initialized ✅")
        return True
    except ImportError:
        logger.error("pygame not installed! Run: pip install pygame")
        return False
    except Exception as e:
        logger.error(f"pygame init failed: {e}")
        return False


# ══════════════════════════════════════════════════════════════════
# CORE SPEAK FUNCTION
# ══════════════════════════════════════════════════════════════════

def speak(text: str) -> bytes:
    """
    Generate audio bytes from ElevenLabs and play via pygame.
    Returns the raw audio bytes.
    """
    print(f"\n  🎤 Generating voice for: \"{text[:80]}{'...' if len(text) > 80 else ''}\"")
    print("  ⏳ Calling ElevenLabs API...")

    t0 = time.time()

    # ── Step 1: Generate via ElevenLabs client ────────────────────
    try:
        from elevenlabs.client import ElevenLabs
        from elevenlabs import VoiceSettings
    except ImportError:
        logger.error("elevenlabs not installed! Run: pip install elevenlabs")
        sys.exit(1)

    client = ElevenLabs(api_key=API_KEY)

    voice_settings = VoiceSettings(
        stability=STABILITY,
        similarity_boost=SIMILARITY_BOOST,
        style=STYLE,
        use_speaker_boost=USE_SPEAKER_BOOST,
    )

    audio_gen = client.text_to_speech.convert(
        text=text,
        voice_id=VOICE_ID,
        model_id=MODEL_ID,
        voice_settings=voice_settings,
        output_format="mp3_44100_128",
    )

    # Collect all chunks into memory (no temp files)
    audio_bytes = b"".join(chunk for chunk in audio_gen if chunk)

    gen_time = time.time() - t0
    print(f"  ✅ Generated {len(audio_bytes) // 1024} KB in {gen_time:.2f}s")

    if not audio_bytes:
        logger.error("ElevenLabs returned empty audio — check API key / Voice ID")
        return b""

    # ── Step 2: Play via pygame (in-memory, zero temp files) ──────
    try:
        import pygame

        buf = io.BytesIO(audio_bytes)
        pygame.mixer.music.stop()
        pygame.mixer.music.load(buf)
        pygame.mixer.music.play()

        print("  🔊 Playing via pygame...")
        clock = pygame.time.Clock()
        while pygame.mixer.music.get_busy():
            clock.tick(10)

        play_time = time.time() - t0 - gen_time
        print(f"  ✅ Playback complete ({play_time:.2f}s playback)")

    except Exception as e:
        logger.error(f"pygame playback failed: {e}")

    return audio_bytes


# ══════════════════════════════════════════════════════════════════
# MAIN TEST RUNNER
# ══════════════════════════════════════════════════════════════════

def main():
    print("\n" + "═" * 62)
    print("  NOVA Voice Test — Pygame Edition")
    print("═" * 62)
    print(f"  API Key  : {API_KEY[:12]}...{API_KEY[-4:]}")
    print(f"  Voice ID : {VOICE_ID}")
    print(f"  Model    : {MODEL_ID}")
    print(f"  Settings : stability={STABILITY} | similarity={SIMILARITY_BOOST} | style={STYLE}")
    print("═" * 62)

    # Init pygame first
    if not init_pygame():
        print("\n  ❌ Cannot continue without pygame. Exiting.")
        sys.exit(1)

    # Use command-line arg or default test message
    if len(sys.argv) > 1:
        test_text = " ".join(sys.argv[1:])
        speak(test_text)
        print("\n" + "═" * 62)
        return

    # Default test suite
    TESTS = [
        ("neutral",  "Hello! Main Nova hoon. Aapki kya help kar sakti hoon aaj?"),
        ("caring",   "Kya hua? Sab theek hai na? Main hoon yahan tere liye."),
        ("excited",  "Yaar! Ho gaya! Main ne kar liya! Finally yeh kaam complete!"),
        ("dramatic", "Ye behind the scenes koi nahi dekhta — par final reel perfect hogi."),
    ]

    print("\n  Running 4 emotion test phrases. Press Ctrl+C to skip any.\n")

    for i, (emotion, text) in enumerate(TESTS, 1):
        print(f"\n  [{i}/4] Emotion: {emotion.upper()}")
        try:
            speak(text)
        except KeyboardInterrupt:
            print("\n  ⏭  Skipped.")
            continue

        if i < len(TESTS):
            print("  ⏸  Pausing 1s before next...")
            time.sleep(1)

    print("\n" + "═" * 62)
    print("  ✅ Voice test complete! Nova is ready.")
    print("═" * 62 + "\n")


if __name__ == "__main__":
    main()
