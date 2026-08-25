# -*- coding: utf-8 -*-
"""
Nova Voice Engine — Standalone Quick Test
==========================================
Run this DIRECTLY without starting the Nova backend server.
No imports from modules/ needed.

Usage:
    cd "h:\Nova Presonal Agent\backend"
    .\venv\Scripts\python.exe test_voice.py
"""

import time
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s]: %(message)s",
    datefmt="%H:%M:%S"
)

# ── LOCKED CREDENTIALS & CONFIG ─────────────────────────────────────
ELEVENLABS_API_KEY  = "sk_9d3355619857b2338c477c869b2f8890bfe930e74e733f12"
ELEVENLABS_VOICE_ID = "1OdiWcH5rqjTEaU7fGu0"
ELEVENLABS_MODEL_ID = "eleven_multilingual_v2"

# Exact voice settings — 100% clone match to Kanika voice
STABILITY        = 0.30
SIMILARITY_BOOST = 1.0    # CRITICAL: 100% clone match
STYLE            = 0.25
SPEAKER_BOOST    = True

# ── TEST SCRIPT (user-specified Reel narration) ──────────────────────
REEL_SCRIPT = (
    "Ye behind the scenes koi nahi dekhta, "
    "phone gira, clip miss hui, "
    "shot ke waqt light hi chali gayi. "
    "Par final reel aise lagni chahiye "
    "ki jaise sab first try mein hua ho."
)

EXTRA_TESTS = {
    "1": ("excited",  "Yaar! Sab ho gaya! Main ne kar liya! Finally!"),
    "2": ("caring",   "Hey, kya hua? Tu theek hai na? Main hoon yahan tere liye."),
    "3": ("playful",  "Seriously? Tu abhi bhi soya hua hai? Uth ja bhai, duniya dekh!"),
    "4": ("neutral",  "Nova is online. All systems are operational. Ready when you are."),
}

EMOTION_PRESETS = {
    "neutral":  {"stability": 0.30, "similarity_boost": 1.0, "style": 0.25},
    "excited":  {"stability": 0.22, "similarity_boost": 1.0, "style": 0.40},
    "caring":   {"stability": 0.38, "similarity_boost": 1.0, "style": 0.18},
    "playful":  {"stability": 0.25, "similarity_boost": 1.0, "style": 0.35},
    "dramatic": {"stability": 0.28, "similarity_boost": 1.0, "style": 0.30},
}


def stream_and_play(text: str, emotion: str = "neutral") -> bool:
    """
    Stream text via ElevenLabs and play in real-time.
    Returns True on success.
    """
    try:
        from elevenlabs.client import ElevenLabs
        from elevenlabs import stream, VoiceSettings
    except ImportError:
        print("\n  [ERROR] elevenlabs not installed.")
        print("  Run: .\\venv\\Scripts\\python.exe -m pip install elevenlabs")
        return False

    preset = EMOTION_PRESETS.get(emotion, EMOTION_PRESETS["neutral"])

    client = ElevenLabs(api_key=ELEVENLABS_API_KEY)

    try:
        print(f"\n  Streaming [{emotion.upper()}]...")
        print(f"  Stability={preset['stability']}  "
              f"Similarity={preset['similarity_boost']}  "
              f"Style={preset['style']}\n")

        t0 = time.time()

        # ── STREAMING CALL ──────────────────────────────────────────
        audio_stream = client.text_to_speech.stream(
            text=text,
            voice_id=ELEVENLABS_VOICE_ID,
            model_id=ELEVENLABS_MODEL_ID,
            voice_settings=VoiceSettings(
                stability=preset["stability"],
                similarity_boost=preset["similarity_boost"],
                style=preset["style"],
                use_speaker_boost=SPEAKER_BOOST,
            ),
            output_format="mp3_44100_128",
        )

        # stream() plays audio chunks in real-time as they arrive
        stream(audio_stream)
        # ───────────────────────────────────────────────────────────

        elapsed = time.time() - t0
        print(f"\n  Done in {elapsed:.2f}s")
        return True

    except Exception as e:
        print(f"\n  [ERROR] {e}")
        return False


def main():
    print("\n" + "=" * 58)
    print("  NOVA Voice Engine — Zero-Latency Streaming Test")
    print("=" * 58)
    print(f"  Voice ID  : {ELEVENLABS_VOICE_ID}")
    print(f"  Model     : {ELEVENLABS_MODEL_ID}")
    print(f"  Stability : {STABILITY}  |  Similarity: {SIMILARITY_BOOST}")
    print(f"  Style     : {STYLE}  |  Speaker Boost: {SPEAKER_BOOST}")
    print("=" * 58)

    # Verify ElevenLabs is installed
    try:
        import elevenlabs
        print(f"\n  elevenlabs {elevenlabs.__version__} -- OK")
    except ImportError:
        print("\n  [ERROR] elevenlabs not installed.")
        print("  Run: .\\venv\\Scripts\\python.exe -m pip install elevenlabs")
        return

    # ── Main Reel Test ───────────────────────────────────────────────
    print(f"\n  Test Script (Reel narration, auto-emotion: DRAMATIC):")
    print(f'  "{REEL_SCRIPT}"')

    success = stream_and_play(REEL_SCRIPT, emotion="dramatic")

    if not success:
        print("\n  Check your API key or internet connection.")
        return

    # ── Emotion Menu ─────────────────────────────────────────────────
    print("\n" + "=" * 58)
    print("  Test more emotions:")
    print("  1 -> Excited   | 2 -> Caring")
    print("  3 -> Playful   | 4 -> Neutral  | q -> Quit")
    print("=" * 58)

    while True:
        try:
            choice = input("\n  Choice: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            break

        if choice == "q":
            break
        elif choice in EXTRA_TESTS:
            emotion, text = EXTRA_TESTS[choice]
            print(f'\n  "{text}"')
            stream_and_play(text, emotion=emotion)
        else:
            print("  Invalid. Press 1-4 or q.")

    print("\n  Test complete.\n")


if __name__ == "__main__":
    main()
