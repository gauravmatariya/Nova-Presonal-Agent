# NOVA project handoff — resume from this exact point

Paste the following prompt into the new Codex account along with this project folder. Treat it as a continuation, not a new build.

---

I need you to continue my existing Windows Electron app project from the exact state described below. Do not restart from scratch, do not replace the app, and do not redesign the UI until the current wake/voice reliability work is complete.

## Project and user context

- Workspace: `G:\Nova Presonal Agent`
- The app is a personal Windows AI assistant named **Nova**. It is an Electron desktop app with a Python FastAPI backend.
- The user speaks Hinglish and wants short, direct status updates in Hinglish.
- The user wants Nova to feel like a companion as well as an agent: it should converse warmly while doing tasks, retain context during separate Live Mode commands, and perform browser/computer tasks truthfully.
- Never claim a feature is perfect, instant, or fully working unless it has been tested in the installed app.
- Never print API keys, `.env` contents, secrets, or credentials.
- Do not record/upload microphone audio for diagnostics. The existing wake system is intentionally local/offline.
- Use the existing app and source tree. Do not create another Nova profile or a new browser profile.

## Current user priorities, in order

1. **Fix the “Hey Nova” / “Noah” wake path first.** The user recently said “Hey Nova” produced no response. Do not jump to browser multitasking until wake reliably opens the overlay and accepts a command again.
2. Nova must speak from the **Hey Nova wake overlay**, not only from the full main app window.
3. Keep one consistent, sweet female voice across Hindi, Roman Hinglish, and English. The voice must never switch mid-response.
4. The screen must not show `SPEAKING` until audible playback actually starts. It may show thinking/preparing while local audio is being generated.
5. Then resume Live Mode multi-turn browser control with the user’s logged-in normal Chrome profile.

## Important user preferences

- Wake aliases should work for **Nova**, **Hey Nova**, **Noah**, **Hey Noah**, and existing phonetic aliases.
- User wants normal Chrome profile **Gaurav** preferred. If Gaurav is unavailable, Nova may use an available normal Chrome window; if no normal Chrome exists, legacy fallback is allowed.
- Do not create, copy, or automatically close a dedicated `NovaProfile` Chrome session.
- Do not close the user’s Chrome tabs or normal browser window as cleanup.
- User wants separate commands with memory, not one giant compound task. Desired sequence:
  1. “YouTube kholo”
  2. later: “sad song search karo”
  3. later: “scroll down”, then “aur karo”
  4. later: “second video chalao” or a precise selection
  5. later: “volume full kar do”
- For vague “play that video”, Nova must ask which numbered result; it must never guess.
- The user asked for a rich 3D UI earlier, but functional wake/voice behavior is currently the priority. Existing visual files must not be casually modified.

## Installed app and runtime layout

- Installed executable: `C:\Users\gaura\AppData\Local\Programs\frontend\Nova.exe`
- Installed ASAR: `C:\Users\gaura\AppData\Local\Programs\frontend\resources\app.asar`
- User data: `C:\Users\gaura\AppData\Roaming\frontend`
- The Electron app intentionally starts in background wake mode. Its full main window is lazy-created only when explicitly opened.
- Backend uses the **source workspace**, not a frozen backend copy:
  - `G:\Nova Presonal Agent\backend\main.py`
  - Python: `G:\Nova Presonal Agent\backend\venv\Scripts\python.exe`
- Electron desktop source changes require ASAR packaging and Nova restart. Backend Python source changes require the Nova backend restart; ASAR packaging is not needed for backend-only code.
- The helper `scratch/recovery-20261001/package-installed.cjs` packages desktop files and verifies protected UI hashes. It now includes `desktop/main/index.cjs` and can copy a rebuilt renderer when `NOVA_VOICE_RENDERER=1`.
- Wait for the packaging command to finish before installing the generated ASAR. A previous partial copy once produced an incomplete app.
- Main window relaunch was fixed: an explicit second launch now creates the lazy window if it does not already exist. This was tested through the normal app UI, but the user wants ordinary testing through the wake overlay.

## Do not change these UI files casually

The user’s existing wake overlay visual design is protected. The package helper checks these exact hashes:

- `public/wake_overlay.html` and `dist/wake_overlay.html`:
  `a1d338370122724c06871ac452bab8116d6d1be01be27dca04b56e391840bc0b`
- `desktop/window/wake_overlay.cjs`:
  `98f93f99a21a5eb19593edb786225f957f52dd41674192b08c4754335dffc8fd`

Do not alter them while resolving wake, voice, browser, or memory logic unless the user explicitly reopens the UI redesign request.

## Current voice implementation

The paid voice path was intentionally removed from normal use because the user did not want recurring fees.

- `nova.config.json` currently sets `voice.tts.provider` to `kokoro-local`.
- `voice.tts.allow_female_fallback` is **false**. This is intentional: the user heard a voice changing mid-reply and asked for no voice switches.
- Do not re-enable ElevenLabs as the main provider. The live endpoint returned HTTP 401 (`MODEL_AUTH_FAILURE`), and it costs money.
- Edge TTS also returned HTTP 403 during this work. Do not silently depend on it.
- A free local Kokoro ONNX voice is installed and used.
  - Runtime package: `kokoro-onnx==0.6.1`, `soundfile==0.14.0`
  - Model: `backend/models/kokoro/kokoro-v1.0.onnx`
  - Voices: `backend/models/kokoro/voices-v1.0.bin`
  - Local implementation: `backend/modules/local_voice.py`
  - Roman-Hinglish speech normalization: `backend/modules/hinglish_speech.py`
- Nova is intentionally locked to the same female local voice `hf_alpha` for English, Hindi, and Hinglish. Pronunciation language may vary, but the speaker identity must not.
- `backend/main.py` has a `kokoro-local` branch in `/api/tts` that returns WAV (`audio/wav`) entirely locally, with no paid API call.
- A silent warm-up thread runs at backend startup so model loading does not block the first reply. It does **not** speak audio.
- Typical installed endpoint evidence after warm-up: local `/api/tts` returned HTTP 200, `X-TTS-Voice: kokoro-local-hf_alpha`, with roughly 2.6 seconds synthesis for a short reply. This is not instant; do not claim zero latency.
- Local quality limitation: common Roman Hindi words are normalized to Hindi script for better speech, but unusual spellings, names, and ambiguous English/Hindi words can still sound wrong. The displayed reply and command routing must remain unchanged; normalization is speech-only.

### Voice state fixes already implemented

- `frontend/desktop/services/nova_voice_manager.cjs` now keeps overlay `THINKING`/`LIVE_THINKING` while audio is being generated. It changes to `SPEAKING`/`LIVE_SPEAKING` only after the background renderer reports actual HTML audio `onplaying`.
- New IPC event: `tts:mp3-playback-started` passes from `wake_background.html` through preload and IPC to `handleMp3PlaybackStarted`.
- Stale or duplicate playback-start events are ignored.
- `frontend/src/services/desktopTtsQueue.js` was also corrected: it no longer declares `PLAYING` before decoding/starting an audio source. It resumes AudioContext if needed, starts the source, then announces playback.
- This main-window change was bundled into a rebuilt renderer. The wake overlay remains the user’s desired path.
- Do not restore the automatic Windows SAPI fallback unless the user explicitly asks for it. The code still exists, but config disables it to preserve one voice.

## Latest wake failure — this is the exact current checkpoint

The user said “Hey Nova” caused nothing to happen. The local backend was checked and showed:

- engine: `VOSK_LOCAL_OFFLINE`
- model: `vosk-model-small-en-us-0.15`
- `wakeEngineReady: READY`
- `wakeArmed: true`
- audio frames were arriving (`wakeAudioFeed: RECEIVING`)
- one websocket stream in `STANDBY`
- no `lastWakePhrase`, no `lastRecognizedText`, and no wake session.

The user then spoke **“Hey Nova”**, paused, then **“Hey Noah”**, and replied that they had completed that test. The previous agent did not get a chance to query diagnostics after this latest speaking test because the user asked for this handoff. This is the first thing to do.

### Wake diagnostics just added

`backend/modules/wake_engine.py` now exposes these in-memory-only diagnostics:

- `audioRms`
- `lastVoiceEnergyTime`
- `lastRecognizedText`
- `lastRecognizedTime`
- existing `lastWakePhrase`, `lastWakeTimestamp`, `lastSessionId`

These diagnostics do not store audio and do not send audio to any cloud service.

### First actions for the next agent

1. Query `http://127.0.0.1:8000/api/wake/diagnostics` immediately. Interpret the post-user-test fields.
2. If `lastWakePhrase` is set, investigate the event bridge from backend WebSocket to `wake_background.html` / overlay. Do not blame the microphone.
3. If `lastRecognizedText` exists but does not match an alias, improve alias matching or Vosk wake grammar carefully, then add a focused test.
4. If there is voice energy but no recognized text, inspect the Vosk recognizer configuration and the actual audio sample format being streamed. A small English Vosk model is currently used. Do not upload audio.
5. If RMS remains very low, determine whether it is a point-in-time quiet sample. Consider adding a rolling 2–3 second peak/mean diagnostic, rather than treating one last-frame RMS as proof that the mic is broken.
6. Verify a real “Hey Nova” overlay response before doing browser work. The user needs to hear it and see it, not only see backend logs.

Relevant files:

- `backend/modules/wake_engine.py`
- `frontend/public/wake_background.html`
- `frontend/desktop/window/wake_background.cjs`
- `frontend/desktop/ipc/index.cjs`
- `frontend/desktop/services/wake_lifecycle.cjs`
- `frontend/desktop/services/command_executor.cjs`
- `frontend/desktop/services/nova_voice_manager.cjs`

## Wake behavior requirements

- Normal mode has a roughly 4-second final-transcript silence window.
- Short fast Live controls such as `scroll`, `scroll down`, `scroll up`, `aur karo`, `pause`, `resume`, and `play` use an 800ms endpoint once recognized. They still require final speech recognition; do not claim sub-second end-to-end microphone behavior until it is tested.
- Use the canonical user-visible overlay as the proof of wake success.
- Nova must only speak while a visible Nova window/overlay exists. The user explicitly does not want unsolicited background speech.
- Closing an interaction cancels pending voice and commands. Preserve this cancellation authority.

## Browser and Live Mode work already completed in source

### Existing Chrome adapter

`backend/modules/existing_chrome.py` controls the user’s normal Chrome using Windows UI accessibility, avoiding CDP profile copying by default.

- Gaurav profile preference is persisted in root `nova.config.json` as `browser.chrome_profile_name = "Gaurav"`.
- The adapter checks Chrome’s native toolbar profile button. Gaurav is preferred.
- If Gaurav is absent, it can select an available normal Chrome window. If no normal window exists, legacy browser fallback can run.
- It excludes Chrome processes containing `NovaProfile`.
- Navigation requires observed address verification.
- Search result selection reads actual accessible YouTube watch links. It must fail honestly if it cannot read results.
- Scroll validates actual vertical movement. Volume requires an observed slider and verified final value.
- Playback verifies state rather than claiming success after a click.
- The user’s Gaurav Chrome profile was observed in a normal Chrome window before.
- **Important limitation:** native accessibility behavior was not fully live-verified for search-result enumeration, scroll, volume, and playback. Do not claim it works until you observe the real controls.

### Conversation memory protections

`backend/modules/nova_router.py` and `backend/modules/browser_agent.py` include these safeguards:

- Successful scroll stores URL + Chrome window handle in the session.
- `aur karo` repeats scroll only if that exact page/window is still observed.
- If page, filter/query, or window changed, it clears scroll-repeat memory and asks for explicit direction.
- A scroll success without an observed URL cannot create repeat memory.
- Ordinal result selection (`second video play karo`) refreshes results in the current interaction and never falls back to stale results.
- If result refresh is empty/fails, old result lists are cleared only for that session and Nova refuses to select a stale video.
- `play that video` asks for a result number/title instead of guessing.
- Background “search and tell me” research has a separate route using research agents and should not focus/open a browser unless the user explicitly asks to search/open visibly.

### Previous evidence and limitations

- Old text-IPC Live testing successfully opened Notepad/Calculator and previously completed a YouTube/Jethalal/scroll/selection sequence in the legacy dedicated-profile mode.
- A later one-minute Live gap test kept a session but failed verification after the second command even though the user said Chrome remained open.
- New normal-Chrome adapter was introduced to address profile/cleanup behavior, but it still needs true installed-app testing.
- Never attribute a Chrome disappearance to the user unless the user says they manually closed/moved it.

## Relevant test status

Run focused tests; do not overstate coverage.

Browser/memory/cancellation regression command:

```powershell
.\backend\venv\Scripts\python.exe -m pytest backend/test_existing_chrome_recovery.py backend/test_conversation_browser_recovery.py backend/test_multitask_stream_recovery.py backend/test_interaction_close.py -q --basetemp=scratch/pytest-nova-resume
```

At the last run, 37 focused browser/memory/multitask/cancellation tests passed.

Voice tests that passed:

```powershell
node --test frontend/test_interaction_authority.cjs frontend/test_voice_playback_state.cjs
node --test frontend/test_desktop_tts_timing.mjs
.\backend\venv\Scripts\python.exe -m pytest backend/test_hinglish_speech.py -q
.\backend\venv\Scripts\python.exe -m py_compile backend/main.py backend/modules/local_voice.py backend/modules/hinglish_speech.py backend/modules/wake_engine.py
```

- Seven desktop voice/cancellation checks passed at one point, plus the main-window playback timing test and five Hinglish normalization tests.
- These are offline tests. They do not prove microphone wake or audible overlay playback.

## Deployment notes

- Package with `node scratch/recovery-20261001/package-installed.cjs`.
- If a React renderer change was made, first build it, then package with `NOVA_VOICE_RENDERER=1` so the rebuilt `dist/index.html` and assets are copied.
- Verify the package helper reports protected UI unchanged before copying it into installed resources.
- Stop/restart **only Nova** when deploying. Do not close Chrome or other user applications.
- Avoid `Nova.exe --exit`; earlier it caused a first-instance/second-instance race. Use the existing CDP close helper only after confirming the overlay target exists, or stop only the identified Nova process tree.
- The last known installed ASAR hash before the final backend-only wake diagnostics was:
  `6F7051D8AB184B31D89A55F17B194777B3E0E23635E7BEDEDF4695DE364D2299`
  Backend source changes after that load from the workspace and were restarted separately.

## Reports and useful artifacts

- `scratch/recovery-20261001/LOCAL_VOICE_20261101.md` — current free local voice, Hinglish, timing, and wake work notes.
- `scratch/recovery-20261001/EXISTING_CHROME_20261031.md` — Chrome profile/memory/multitask recovery notes.
- `scratch/recovery-20261001/MULTITASK_RECOVERY_20261029.md` — prior parallel website + YouTube evidence.
- `scratch/recovery-20261001/gap-live-oct30.json` — old failed one-minute-gap evidence; do not call it a pass.
- `scratch/recovery-20261001/check-local-voice.py` and generated `local-hinglish.wav` — local voice samples.

## How to communicate with the user

- Speak Hinglish naturally and concisely.
- Give a short update before tool work and at meaningful milestones.
- Do not repeatedly ask the user to perform the same test without first reading the new diagnostics.
- For real microphone tests, ask only after code/diagnostic evidence is ready, then keep the test simple.
- The user is frustrated by long promises. Implement, verify, and say exactly what is still pending.
- Do not open the full Nova app just to prove voice unless necessary; the user specifically wants wake-overlay behavior.

## Immediate continuation task

Start by reading this handoff and `LOCAL_VOICE_20261101.md`, then query `/api/wake/diagnostics` after the user’s last `Hey Nova` / `Hey Noah` test. Fix the actual wake failure first. Once wake opens the overlay reliably and the user confirms one consistent voice with `SPEAKING` synchronized to sound, resume the separate-command Live Mode test in normal Chrome Gaurav:

`YouTube kholo` → wait → `sad song search karo` → `scroll down` → `aur karo` → select a numbered video → `volume full kar do`.

Verify each action visibly and truthfully; do not run them as one combined command.

---

End of handoff prompt.
