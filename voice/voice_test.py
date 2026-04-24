from TTS.api import TTS

tts = TTS(model_name="tts_models/en/vctk/vits")

tts.tts_to_file(
    text="Good evening sir. All systems are online.",
    speaker="p236",
    file_path="jarvis.wav"
)

print("Voice created: jarvis.wav")
