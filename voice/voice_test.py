from TTS.api import TTS

tts = TTS(model_name="tts_models/en/vctk/vits")

tts.tts_to_file(
    text="Good evening sir. All systems are online.",
    speaker="p225",
    file_path="nova.wav"
)

print("Voice created: nova.wav")
