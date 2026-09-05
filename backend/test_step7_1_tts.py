import asyncio
import time
import os
import edge_tts

TEST_PHRASES = [
    ("phrase_1_haan", "Haan, main yahin hoon."),
    ("phrase_2_chrome", "Chrome already open hai, main usi window ko use kar raha hoon."),
    ("phrase_3_agent", "Agent.py ka newer version disk par mila hai. Main pehle compare karta hoon."),
    ("phrase_4_conflict", "Save conflict aa gaya hai, isliye main file ko overwrite nahi kar raha."),
    ("phrase_5_result", "Ho gaya. Maine result verify kar liya hai."),
    ("phrase_6_english", "Sure, I am opening Chrome."),
    ("phrase_7_vscode", "VS Code open ho gaya hai. Ab file save karke run karta hoon.")
]

VOICE = "hi-IN-SwaraNeural"
RATE = "+5%"
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "tts_test_outputs")

async def test_tts_generation():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    print("=" * 65)
    print(f"  NOVA STEP 7.1: NATURAL INDIAN HINDI/HINGLISH TTS AUDIT")
    print(f"  Voice: {VOICE} | Rate: {RATE}")
    print("=" * 65)

    all_passed = True
    for key, text in TEST_PHRASES:
        out_path = os.path.join(OUTPUT_DIR, f"{key}.mp3")
        start = time.time()
        try:
            # Clean / expand text identically to backend/main.py
            expanded_text = text.replace("VS Code", "Visual Studio Code")
            expanded_text = expanded_text.replace("API", "A P I")
            expanded_text = expanded_text.replace("URL", "U R L")
            expanded_text = expanded_text.replace("CMD", "C M D")

            communicate = edge_tts.Communicate(expanded_text, VOICE, rate=RATE)
            await communicate.save(out_path)
            latency_ms = (time.time() - start) * 1000
            file_size = os.path.getsize(out_path)

            print(f"  [PASS] {key}:")
            print(f"         Text:    \"{text}\"")
            print(f"         Latency: {latency_ms:.1f}ms | Size: {file_size} bytes")
            print(f"         File:    {out_path}")
            assert file_size > 1000, f"File {out_path} too small ({file_size} bytes)"
        except Exception as e:
            print(f"  [FAIL] {key}: {e}")
            all_passed = False

    print("=" * 65)
    if all_passed:
        print(f"  ALL {len(TEST_PHRASES)} HINDI/HINGLISH PHRASES GENERATED SUCCESSFULLY!")
    else:
        print("  SOME PHRASES FAILED GENERATION")
    print("=" * 65)

if __name__ == "__main__":
    asyncio.run(test_tts_generation())
