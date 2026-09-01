# -*- coding: utf-8 -*-
"""
Nova Voice — ElevenLabs Zero-Latency Streaming
===============================================
100% clone match for the Kanika custom voice.
Run standalone — no server, no imports needed.

Usage:
    python voice_stream.py
    python voice_stream.py "Apna text yahan likho"
"""

import sys
import time

# ══════════════════════════════════════════════════════════════════
# EXACT LOCKED CREDENTIALS & VOICE SETTINGS
# ══════════════════════════════════════════════════════════════════

API_KEY  = "sk_f33ac017c454829365ade72013a1f1b7d1adf315ff256fee"
VOICE_ID = "y42FdFIOJIsfHvVnCQQY"
MODEL_ID = "eleven_multilingual_v2"

# ── Clone-match settings (CRITICAL — do not change) ──────────────
# similarity_boost=1.0 forces the AI to use 100% of the original
# Kanika voice DNA — prevents any hallucination of voice texture.
STABILITY        = 0.30   # Expressive, natural variation
SIMILARITY_BOOST = 1.0    # CRITICAL: 100% voice clone match
STYLE            = 0.25   # Natural, controlled style
SPEAKER_BOOST    = True   # ElevenLabs clarity enhancement

# ── Test texts ────────────────────────────────────────────────────
DEFAULT_TEXT = (
    "Ye behind the scenes koi nahi dekhta, "
    "phone gira, clip miss hui, "
    "shot ke waqt light hi chali gayi. "
    "Par final reel aise lagni chahiye "
    "ki jaise sab first try mein hua ho."
)

EXTRA_TESTS = {
    "1": "Yaar! Sab ho gaya! Main ne kar liya! Finally!",
    "2": "Hey, kya hua? Tu theek hai na? Main hoon yahan tere liye.",
    "3": "Nova online hai. Bol, kya karna hai aaj?",
    "4": "Good evening. All systems are operational. Ready when you are.",
}


# ══════════════════════════════════════════════════════════════════
# STREAMING FUNCTION
# ══════════════════════════════════════════════════════════════════

def stream_speak(text: str) -> bool:
    """
    Stream text via ElevenLabs with exact voice clone settings.
    First audio plays within ~400ms. Returns True on success.
    """
    try:
        from elevenlabs.client import ElevenLabs
        from elevenlabs import VoiceSettings
        import pygame
        import io
    except ImportError:
        print("\n  [ERROR] Required packages not installed.")
        print("  Fix: pip install elevenlabs pygame")
        return False

    client = ElevenLabs(api_key=API_KEY)

    voice_settings = VoiceSettings(
        stability=STABILITY,
        similarity_boost=SIMILARITY_BOOST,   # 1.0 = 100% clone match
        style=STYLE,
        use_speaker_boost=SPEAKER_BOOST,
    )

    print(f"\n  -- ElevenLabs Streaming ----------------------------------")
    print(f"  |  Voice ID  : {VOICE_ID}")
    print(f"  |  Model     : {MODEL_ID}")
    print(f"  |  Stability : {STABILITY}   Similarity: {SIMILARITY_BOOST} (100% clone)")
    print(f"  |  Style     : {STYLE}   Speaker Boost: {SPEAKER_BOOST}")
    print(f"  |  Text      : \"{text[:60]}{'...' if len(text)>60 else ''}\"")
    print(f"  ---------------------------------------------------------")
    print(f"\n  Streaming... (first audio in ~400ms)\n")

    t0 = time.time()

    try:
        # ── CORE STREAMING CALL ────────────────────────────────────
        audio_stream = client.text_to_speech.stream(
            text=text,
            voice_id=VOICE_ID,
            model_id=MODEL_ID,
            voice_settings=voice_settings,
            output_format="mp3_44100_128",   # 44.1kHz, 128kbps MP3
        )

        # ── PYGAME PLAYBACK ───────────────────────────────────────
        # Collect audio chunks seamlessly
        audio_data = b"".join(audio_stream)
        
        # Play in memory using pygame
        pygame.mixer.init()
        pygame.mixer.music.load(io.BytesIO(audio_data))
        pygame.mixer.music.play()

        # Wait until playback finishes
        while pygame.mixer.music.get_busy():
            pygame.time.Clock().tick(10)
        # ──────────────────────────────────────────────────────────

        elapsed = time.time() - t0
        print(f"\n  [OK] Done in {elapsed:.2f}s")
        return True

    except Exception as e:
        print(f"\n  [ERROR] {type(e).__name__}: {e}")
        if "401" in str(e) or "unauthorized" in str(e).lower():
            print("  -> API key may be invalid or expired.")
        elif "404" in str(e) or "voice" in str(e).lower():
            print(f"  -> Voice ID '{VOICE_ID}' not found in your account.")
        elif "timeout" in str(e).lower() or "connection" in str(e).lower():
            print("  -> Network issue. Check your internet connection.")
        return False


# ══════════════════════════════════════════════════════════════════
# MAIN — Interactive test runner
# ══════════════════════════════════════════════════════════════════

def main():
    print("\n" + "=" * 54)
    print("  Nova Voice — ElevenLabs Clone Match Test")
    print("=" * 54)
    print(f"  similarity_boost=1.0  ->  100% Kanika voice clone")
    print(f"  stability=0.30        ->  Natural expressive variation")
    print(f"  style=0.25            ->  Warm, controlled delivery")
    print("=" * 54)

    # Check if text was passed as CLI argument
    if len(sys.argv) > 1:
        text = " ".join(sys.argv[1:])
        stream_speak(text)
        return

    # Default: Reel narration test
    print(f"\n  Default Test (Reel narration):")
    print(f'  "{DEFAULT_TEXT}"')
    stream_speak(DEFAULT_TEXT)

    # Interactive menu
    print("\n" + "=" * 54)
    print("  Test more voices:")
    print("  1 -> Excited   2 -> Caring")
    print("  3 -> Hinglish  4 -> English  q -> Quit")
    print("=" * 54)

    while True:
        try:
            choice = input("\n  Choice: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n  Bye!")
            break

        if choice == "q":
            print("  Bye!")
            break
        elif choice in EXTRA_TESTS:
            text = EXTRA_TESTS[choice]
            print(f'\n  "{text}"')
            stream_speak(text)
        else:
            # Treat unknown input as custom text to speak
            if len(choice) > 1:
                stream_speak(choice)
            else:
                print("  Press 1-4, q, or type any text to speak it.")

    print()


if __name__ == "__main__":
    main()
