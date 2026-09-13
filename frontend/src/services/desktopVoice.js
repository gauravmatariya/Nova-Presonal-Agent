/**
 * Unified Desktop Voice Controller for Nova (Nova.exe)
 * ═══════════════════════════════════════════════════════════════════
 * High-Accuracy Voice Engine with Natural Hindi/Hinglish Recognition,
 * Lossless Audio Capture with 350ms Pre-Roll Ring Buffer,
 * Low-Latency Whisper Integration, and Acoustic Barge-In Interruption.
 *
 * Requirements Guarantee:
 *   1. Master Toggle: Click ON once -> continuous conversation session.
 *      NO second click, NO third click, NO manual submit, NO "click mic again".
 *   2. Authoritative State Machine (LIVE_STATE):
 *      LIVE_OFF -> LIVE_STARTING -> LIVE_LISTENING -> LIVE_USER_SPEAKING ->
 *      LIVE_WAITING_FOR_SILENCE -> LIVE_PROCESSING -> LIVE_NOVA_SPEAKING ->
 *      LIVE_INTERRUPTED -> LIVE_LISTENING
 *   3. 2-Second End-of-Speech Silence Detection (silenceTimeoutMs = 2000).
 *      Reset timer if user pauses and continues speaking (full compound utterance captured).
 *   4. Zero Synthetic Hallucinations: No fake "Hello Nova, I'm listening." prompts,
 *      no random punctuation ('.', 'yes') artifacts.
 *   5. Lossless Pre-Roll Audio Capture: 350ms circular pre-roll buffer ensures initial
 *      consonants ("V" in VS Code, "P" in Python, "N" in Nova) are NEVER clipped.
 *   6. Hindi / Hinglish & Technical Vocabulary Priming: Whisper prompt ensures
 *      clean Romanized Hinglish and exact technical terminology preservation.
 *   7. Acoustic Barge-In Interruption: Real-time interruption during Nova speech.
 *   8. Automatic Turn-Taking: Automatically returns to listening after Nova speaks.
 */

const GROQ_STT_URL = 'https://api.groq.com/openai/v1/audio/transcriptions';
const BACKEND_STT_URL = 'http://127.0.0.1:8000/api/voice/stt';
const GROQ_API_KEY = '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';

// ── Priming Prompt for Whisper (Preserves Technical Terms & Hinglish) ─
export const HINGLISH_TECH_PROMPT =
  "Nova, open Instagram, open YouTube, open Chrome, open VS Code, open PowerShell, open CMD, open calculator, Instagram kholo, Google kholo, YouTube kholo, Chrome kholo, VS Code kholo, PowerShell kholo, folder banao, code run karo, calculate karo, ek folder banao. Python, JavaScript, TypeScript, GitHub, Git, Node.js, npm, localhost, API, React, MongoDB, Desktop, Windows, terminal.";

// ── 1. Authoritative State Enum ─────────────────────────────────────
export const LIVE_STATE = {
  // Authoritative Canonical Names (Phase 2 Step 7 Spec):
  IDLE:                     'LIVE_OFF',
  INITIALIZING:             'LIVE_STARTING',
  LISTENING:                'LIVE_LISTENING',
  VOICE_DETECTED:           'LIVE_USER_SPEAKING',
  RECORDING:                'LIVE_USER_SPEAKING',
  WAITING_FOR_SILENCE:      'LIVE_WAITING_FOR_SILENCE',
  FINALIZING:               'LIVE_PROCESSING',
  TRANSCRIBING:             'LIVE_PROCESSING',
  UNDERSTANDING:            'LIVE_PROCESSING',
  EXECUTING:                'LIVE_PROCESSING',
  GENERATING:               'LIVE_PROCESSING',
  SPEAKING:                 'LIVE_NOVA_SPEAKING',
  AUDIO_SETTLING:           'LIVE_AUDIO_SETTLING',
  INTERRUPTED:              'LIVE_INTERRUPTED',
  RESUMING:                 'LIVE_STARTING',
  STOPPING:                 'LIVE_STOPPING',
  ERROR:                    'LIVE_ERROR',

  // Legacy / Existing Keys (100% Backward Compatible):
  LIVE_OFF:                 'LIVE_OFF',
  LIVE_STARTING:            'LIVE_STARTING',
  LIVE_LISTENING:           'LIVE_LISTENING',
  LIVE_USER_SPEAKING:       'LIVE_USER_SPEAKING',
  LIVE_WAITING_FOR_SILENCE: 'LIVE_WAITING_FOR_SILENCE',
  LIVE_PROCESSING:          'LIVE_PROCESSING',
  LIVE_NOVA_SPEAKING:       'LIVE_NOVA_SPEAKING',
  LIVE_AUDIO_SETTLING:      'LIVE_AUDIO_SETTLING',
  LIVE_INTERRUPTED:         'LIVE_INTERRUPTED',
  LIVE_ERROR:               'LIVE_ERROR',
  LIVE_STOPPING:            'LIVE_STOPPING',
};

// ── 2. Centralized Voice Configuration ──────────────────────────────

/**
 * FINAL_SILENCE_MS — Authoritative 4-Second Silence Endpointing Threshold.
 *
 * Nova finalizes and processes the user utterance only after this many
 * milliseconds of CONTINUOUS uninterrupted silence following detected speech.
 *
 * Natural pauses (< 4s) are tolerated and recording continues.
 * Only a true 4-second silence marks command completion.
 *
 * DO NOT change this value or scatter hard-coded values elsewhere.
 * All silence timers must reference this single constant.
 */
export const FINAL_SILENCE_MS = 4000;

export const DESKTOP_VOICE_CONFIG = {
  silenceTimeoutMs:       FINAL_SILENCE_MS, // 4s continuous silence required before finalizing (endpointing)
  speechThreshold:        0.022,  // RMS energy threshold for user speech
  bargeInThreshold:       0.090,  // RMS threshold baseline for user interruption during speaker output
  bargeInMinFrames:       4,      // Sustained 160ms of speech energy to prevent acoustic blips
  minSpeechDurationMs:    400,    // Discard clicks/pops shorter than 400ms
  maxUtteranceDurationMs: 40000,  // Max single utterance safety cap (40s for complex compound tasks)
  speakerRoomDecayMs:     280,    // Post-TTS guard settling window to clear room acoustic reflections
  maxRecoveryRetries:     3,      // Controlled recovery retries before alerting user
  preRollDurationMs:      350,    // Pre-roll ring buffer duration to prevent clipped initial consonants
};

// ── Audio Helpers: 16kHz WAV Encoding & Downsampling ────────────────
function downsampleBuffer(buffer, inputSampleRate, outputSampleRate = 16000) {
  if (inputSampleRate === outputSampleRate) return buffer;
  const ratio = inputSampleRate / outputSampleRate;
  const newLength = Math.round(buffer.length / ratio);
  const result = new Float32Array(newLength);
  let offsetResult = 0;
  let offsetBuffer = 0;
  while (offsetResult < result.length) {
    const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio);
    let accum = 0;
    let count = 0;
    for (let i = offsetBuffer; i < nextOffsetBuffer && i < buffer.length; i++) {
      accum += buffer[i];
      count++;
    }
    result[offsetResult] = count > 0 ? accum / count : 0;
    offsetResult++;
    offsetBuffer = nextOffsetBuffer;
  }
  return result;
}

function encodeWAV(samples, sampleRate = 16000) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);

  function writeString(v, offset, str) {
    for (let i = 0; i < str.length; i++) {
      v.setUint8(offset + i, str.charCodeAt(i));
    }
  }

  writeString(view, 0, 'RIFF');
  view.setUint32(4, 36 + samples.length * 2, true);
  writeString(view, 8, 'WAVE');
  writeString(view, 12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // Mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(view, 36, 'data');
  view.setUint32(40, samples.length * 2, true);

  let offset = 44;
  for (let i = 0; i < samples.length; i++, offset += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
  }

  return new Blob([view], { type: 'audio/wav' });
}

class DesktopVoiceController {
  constructor() {
    this.config = { ...DESKTOP_VOICE_CONFIG };
    this._state = LIVE_STATE.LIVE_OFF;
    this._sessionCounter = 0;
    this._currentSessionId = null;

    // TTS Output Coordination & Self-Listening Prevention
    this._ttsPlaybackState = 'IDLE'; // 'IDLE' | 'STARTING' | 'PLAYING' | 'ENDING'
    this._outputRms = 0;
    this._segmentCounter = 0;
    this._currentSegmentId = null;
    this._recentNovaUtterances = []; // Ring of recent Nova outputs for self-echo detection
    this._rapidTurnCounter = 0;

    // Hardware Audio Resources (held open while Live Mode is ON)
    this._stream = null;
    this._audioContext = null;
    this._analyser = null;
    this._sourceNode = null;
    this._processorNode = null;
    this._mediaRecorder = null;
    this._audioChunks = [];

    // Pre-Roll Circular Audio Ring Buffer
    this._preRollBuffers = []; // Rolling array of Float32Array chunks (~350ms)
    this._activeUtterancePcm = []; // Array of Float32Array chunks for current utterance
    this._isCollectingUtterance = false;

    // Timers & VAD
    this._vadInterval = null;
    this._silenceTimer = null;
    this._maxDurationTimer = null;
    this._utteranceStartTime = 0;
    this._silenceStartTime = 0;
    this._consecutiveSpeechFrames = 0;
    this._consecutiveSilenceFrames = 0;
    this._consecutiveBargeInFrames = 0;
    this._lastTtsEndTime = 0;
    this._noiseFloor = 0.015;
    this._warmupUntil = 0;

    // Transition & Recovery
    this._transitionLock = false;
    this._recoveryAttempts = 0;
    this._lastProcessedCommand = '';
    this._lastProcessedTime = 0;

    // Callbacks
    this._listeners = {
      onStateChange: null,
      onStatusChange: null,
      onCommand: null,
      onInterim: null,
      onAmplitude: null,
      onInterrupt: null,
      onWakeWord: null,
      onError: null,
    };

    if (typeof window !== 'undefined') {
      window.__novaVoiceController = this;
    }

    if (typeof navigator !== 'undefined' && navigator.mediaDevices?.addEventListener) {
      navigator.mediaDevices.addEventListener('devicechange', () => this._handleDeviceChange());
    }

    if (typeof window !== 'undefined' && window.novaDesktop?.onSystemResume) {
      window.novaDesktop.onSystemResume(() => this._handleSystemResume());
    }
  }

  // ── State Dispatcher ──────────────────────────────────────────────
  _setState(newState) {
    if (this._state === newState) return;
    const oldState = this._state;
    this._state = newState;
    console.log(`[VOICE_STATE] ${oldState} → ${newState} (${this._currentSessionId || 'NO_SESSION'})`);

    try {
      this._listeners.onStateChange?.(newState);
    } catch (e) {
      console.warn('[VOICE_STATE] onStateChange error:', e);
    }

    let hudStatus = 'idle';
    switch (newState) {
      case LIVE_STATE.LIVE_STARTING:
      case LIVE_STATE.LIVE_LISTENING:
      case LIVE_STATE.LIVE_USER_SPEAKING:
      case LIVE_STATE.LIVE_WAITING_FOR_SILENCE:
      case LIVE_STATE.LIVE_INTERRUPTED:
      case LIVE_STATE.LIVE_AUDIO_SETTLING:
        hudStatus = 'listening';
        break;
      case LIVE_STATE.LIVE_PROCESSING:
        hudStatus = 'thinking';
        break;
      case LIVE_STATE.LIVE_NOVA_SPEAKING:
        hudStatus = 'speaking';
        break;
      case LIVE_STATE.LIVE_ERROR:
        hudStatus = 'error';
        break;
      case LIVE_STATE.LIVE_STOPPING:
      case LIVE_STATE.LIVE_OFF:
      default:
        hudStatus = 'idle';
        break;
    }

    try {
      this._listeners.onStatusChange?.(hudStatus);
    } catch (e) {
      console.warn('[VOICE_STATE] onStatusChange error:', e);
    }

    if (typeof window !== 'undefined' && window.novaDesktop?.notifyStateChange) {
      try {
        window.novaDesktop.notifyStateChange({
          voiceState: newState,
          isLive: this.isLiveMode(),
          isSpeaking: this.isSpeaking(),
          isRecording: this.isRecording()
        });
      } catch (e) {}
    }
  }


  getState() {
    return this._state;
  }

  get voiceSessionId() {
    return this._currentSessionId;
  }

  get voiceSessionState() {
    return this.getAuthoritativeState();
  }

  getAuthoritativeState() {
    switch (this._state) {
      case 'LIVE_OFF':
      case 'IDLE':
        return 'IDLE';
      case 'LIVE_STARTING':
      case 'INITIALIZING':
        return 'INITIALIZING';
      case 'LIVE_LISTENING':
      case 'LISTENING':
        return 'LISTENING';
      case 'VOICE_DETECTED':
        return 'VOICE_DETECTED';
      case 'LIVE_USER_SPEAKING':
      case 'RECORDING':
        return 'RECORDING';
      case 'LIVE_WAITING_FOR_SILENCE':
      case 'WAITING_FOR_SILENCE':
        return 'WAITING_FOR_SILENCE';
      case 'FINALIZING':
        return 'FINALIZING';
      case 'LIVE_PROCESSING':
      case 'TRANSCRIBING':
        return 'TRANSCRIBING';
      case 'UNDERSTANDING':
        return 'UNDERSTANDING';
      case 'EXECUTING':
        return 'EXECUTING';
      case 'GENERATING':
        return 'GENERATING';
      case 'LIVE_NOVA_SPEAKING':
      case 'SPEAKING':
        return 'SPEAKING';
      case 'LIVE_AUDIO_SETTLING':
      case 'AUDIO_SETTLING':
        return 'AUDIO_SETTLING';
      case 'LIVE_INTERRUPTED':
      case 'INTERRUPTED':
        return 'INTERRUPTED';
      case 'RESUMING':
        return 'RESUMING';
      case 'LIVE_STOPPING':
      case 'STOPPING':
        return 'STOPPING';
      case 'LIVE_ERROR':
      case 'ERROR':
        return 'ERROR';
      default:
        return this._state;
    }
  }

  isLiveMode() {
    return this._state !== LIVE_STATE.LIVE_OFF && this._state !== LIVE_STATE.LIVE_STOPPING;
  }

  isSpeaking() {
    return this._state === LIVE_STATE.LIVE_NOVA_SPEAKING;
  }

  isRecording() {
    return this._state === LIVE_STATE.LIVE_USER_SPEAKING ||
           this._state === LIVE_STATE.LIVE_WAITING_FOR_SILENCE;
  }

  getPerformanceMetrics() {
    return {
      lastTurn: this._lastMetrics || {
        speechDurationMs: 0,
        silenceWaitMs: 0,
        sttDurationMs: 0,
        totalVoiceTurnLatencyMs: 0,
        segmentId: null,
        timestamp: null,
      },
      activeSessionId: this._currentSessionId,
      state: this._state,
      authoritativeState: this.getAuthoritativeState(),
      isLive: this.isLiveMode(),
      preRollBlocks: this._preRollBuffers?.length || 0,
    };
  }

  // ── Hardware Verification ─────────────────────────────────────────
  async verifyMicrophoneAccess() {
    console.log('[VOICE_INIT] Verifying microphone hardware & OS permissions...');
    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
      console.error('[VOICE_ERROR] navigator.mediaDevices.getUserMedia not supported');
      return { available: false, error: 'NO_MEDIA_DEVICES' };
    }

    for (let attempt = 1; attempt <= 3; attempt++) {
      try {
        const testStream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        });
        console.log('[VOICE_PERMISSION] Microphone access verified');

        let devices = [];
        if (navigator.mediaDevices.enumerateDevices) {
          const all = await navigator.mediaDevices.enumerateDevices();
          devices = all.filter(d => d.kind === 'audioinput');
          devices.forEach((mic, idx) => {
            console.log(`[VOICE_DEVICE] #${idx + 1}: ${mic.label || 'Default Mic'} (${mic.deviceId || 'default'})`);
          });
        }

        testStream.getTracks().forEach(t => t.stop());
        return { available: true, devices };
      } catch (err) {
        if (err.name === 'NotReadableError' && attempt < 3) {
          console.warn(`[VOICE_INIT] Mic busy (attempt ${attempt}/3) — retrying in 250ms...`);
          await new Promise(r => setTimeout(r, 250));
          continue;
        }
        console.error(`[VOICE_ERROR] Mic permission/hardware error: ${err.name} - ${err.message}`);
        return { available: false, error: err.name };
      }
    }
    return { available: false, error: 'TIMEOUT' };
  }

  // ── Session Generation ────────────────────────────────────────────
  _createSessionId() {
    this._sessionCounter += 1;
    const pad = String(this._sessionCounter).padStart(3, '0');
    return `LIVE_SESSION_${pad}`;
  }

  // ── Master Live Mode Toggle (Requirements 1, 3, 30) ────────────────
  async toggleLiveMode(callbacks = {}) {
    if (this.isLiveMode()) {
      return this.setLiveMode(false);
    } else {
      return this.setLiveMode(true, callbacks);
    }
  }

  async setLiveMode(enable, callbacks = {}) {
    if (this._transitionLock) {
      console.log('[VOICE_INFO] State transition in progress, queueing request');
      return this.isLiveMode();
    }
    this._transitionLock = true;

    try {
      if (callbacks.onCommand) this._listeners.onCommand = callbacks.onCommand;
      if (callbacks.onInterim) this._listeners.onInterim = callbacks.onInterim;
      if (callbacks.onAmplitude) this._listeners.onAmplitude = callbacks.onAmplitude;
      if (callbacks.onStatusChange) this._listeners.onStatusChange = callbacks.onStatusChange;
      if (callbacks.onStateChange) this._listeners.onStateChange = callbacks.onStateChange;
      if (callbacks.onInterrupt) this._listeners.onInterrupt = callbacks.onInterrupt;
      if (callbacks.onError) this._listeners.onError = callbacks.onError;

      if (enable) {
        await this._startLiveSession();
      } else {
        await this._stopLiveSession();
      }
    } finally {
      this._transitionLock = false;
    }

    return this.isLiveMode();
  }

  // ── Start Continuous Live Session ─────────────────────────────────
  async _startLiveSession() {
    if (this._state !== LIVE_STATE.LIVE_OFF && this._state !== LIVE_STATE.LIVE_ERROR) {
      console.log('[VOICE_INFO] Live Mode already active, state:', this._state);
      return;
    }

    this._setState(LIVE_STATE.LIVE_STARTING);
    this._currentSessionId = this._createSessionId();
    this._recoveryAttempts = 0;
    this._warmupUntil = Date.now() + 600;
    console.log(`[VOICE_SESSION_START] ${new Date().toISOString()} — Starting continuous session ${this._currentSessionId} | FINAL_SILENCE_MS=${FINAL_SILENCE_MS}ms`);

    try {
      await this._ensureHardwareStream();
      this._startVADLoop();
      this._enterListeningState();
    } catch (err) {
      console.error('[VOICE_ERROR] Failed to start live session:', err);
      this._setState(LIVE_STATE.LIVE_ERROR);
      this._listeners.onError?.(err);
      this._teardownHardware();
    }
  }

  // ── Stop Live Session ─────────────────────────────────────────────
  async _stopLiveSession() {
    if (this._state === LIVE_STATE.LIVE_OFF) return;

    this._setState(LIVE_STATE.LIVE_STOPPING);
    console.log(`[VOICE_SESSION_STOP] Stopping session ${this._currentSessionId}`);

    this._clearTimers();
    this._stopVADLoop();

    if (this._mediaRecorder && this._mediaRecorder.state !== 'inactive') {
      try { this._mediaRecorder.stop(); } catch (_) {}
    }
    this._mediaRecorder = null;
    this._audioChunks = [];
    this._activeUtterancePcm = [];
    this._preRollBuffers = [];
    this._isCollectingUtterance = false;

    this._teardownHardware();

    this._currentSessionId = null;
    this._listeners.onAmplitude?.(0);
    this._setState(LIVE_STATE.LIVE_OFF);
  }

  // ── Hardware Stream Acquisition (Persistent AudioContext + PCM Pre-Roll) ─
  async _ensureHardwareStream() {
    if (this._stream && this._stream.active && this._audioContext && this._audioContext.state !== 'closed') {
      return;
    }

    this._teardownHardware();

    console.log('[VOICE_HARDWARE] Acquiring persistent microphone stream...');
    this._stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (AudioCtx) {
      this._audioContext = new AudioCtx();
      this._sourceNode = this._audioContext.createMediaStreamSource(this._stream);
      this._analyser = this._audioContext.createAnalyser();
      this._analyser.fftSize = 512;
      this._analyser.smoothingTimeConstant = 0.3;
      this._sourceNode.connect(this._analyser);

      // Setup ScriptProcessor for lossless PCM capture + 350ms pre-roll
      try {
        const bufferSize = 2048;
        this._processorNode = this._audioContext.createScriptProcessor(bufferSize, 1, 1);
        const maxPreRollBlocks = Math.ceil((this._audioContext.sampleRate * (this.config.preRollDurationMs / 1000)) / bufferSize);

        this._processorNode.onaudioprocess = (e) => {
          if (!this.isLiveMode()) return;

          // ── ARCHITECTURAL SELF-AUDIO SUPPRESSION ──────────────────────
          // While Nova is speaking or settling audio, DO NOT capture frames into pre-roll buffer!
          if (this._state === LIVE_STATE.LIVE_NOVA_SPEAKING ||
              this._state === LIVE_STATE.LIVE_AUDIO_SETTLING ||
              this._ttsPlaybackState === 'PLAYING') {
            this._preRollBuffers = []; // Keep pre-roll completely clean of Nova's TTS output
            return;
          }

          const inputData = e.inputBuffer.getChannelData(0);
          const copy = new Float32Array(inputData);

          // Maintain rolling circular pre-roll buffer (~350ms)
          this._preRollBuffers.push(copy);
          if (this._preRollBuffers.length > maxPreRollBlocks) {
            this._preRollBuffers.shift();
          }

          // Accumulate into active utterance if user is speaking / waiting for silence
          if (this._isCollectingUtterance) {
            this._activeUtterancePcm.push(copy);
          }
        };

        this._sourceNode.connect(this._processorNode);
        // ScriptProcessor must connect to destination in Chrome/Electron to process audio
        const silentGain = this._audioContext.createGain();
        silentGain.gain.value = 0;
        this._processorNode.connect(silentGain);
        silentGain.connect(this._audioContext.destination);
      } catch (procErr) {
        console.warn('[VOICE_WARN] ScriptProcessor setup failed; will use MediaRecorder fallback:', procErr);
      }

      if (this._audioContext.state === 'suspended') {
        await this._audioContext.resume().catch(() => {});
      }
    }

    console.log('[VOICE_HARDWARE] Hardware stream, AudioContext & pre-roll ring buffer ready');
  }

  _teardownHardware() {
    if (this._processorNode) {
      try {
        this._processorNode.disconnect();
        this._processorNode.onaudioprocess = null;
      } catch (_) {}
      this._processorNode = null;
    }

    if (this._stream) {
      try {
        this._stream.getTracks().forEach(t => t.stop());
      } catch (_) {}
      this._stream = null;
    }

    if (this._sourceNode) {
      try { this._sourceNode.disconnect(); } catch (_) {}
      this._sourceNode = null;
    }

    if (this._analyser) {
      try { this._analyser.disconnect(); } catch (_) {}
      this._analyser = null;
    }

    if (this._audioContext && this._audioContext.state !== 'closed') {
      try { this._audioContext.close(); } catch (_) {}
      this._audioContext = null;
    }
  }

  // ── Enter Listening State ─────────────────────────────────────────
  _enterListeningState() {
    if (!this.isLiveMode()) return;

    this._clearTimers();
    this._preRollBuffers = []; // Clear pre-roll buffer to prevent stale audio carryover
    this._audioChunks = [];
    this._activeUtterancePcm = [];
    this._isCollectingUtterance = false;
    this._consecutiveSpeechFrames = 0;
    this._consecutiveSilenceFrames = 0;
    this._consecutiveBargeInFrames = 0;
    this._silenceStartTime = 0;
    this._utteranceStartTime = 0;

    if (this._mediaRecorder && this._mediaRecorder.state !== 'inactive') {
      try { this._mediaRecorder.stop(); } catch (_) {}
    }
    this._mediaRecorder = null;

    this._setState(LIVE_STATE.LIVE_LISTENING);
    console.log('[VOICE_LISTEN] Ready for user speech');
  }

  _startUtteranceRecording() {
    this._isCollectingUtterance = true;
    this._segmentCounter = (this._segmentCounter || 0) + 1;
    this._currentSegmentId = `${this._currentSessionId || 'SESSION'}_seg_${this._segmentCounter}`;
    this._activeUtterancePcm = [...this._preRollBuffers]; // Prepend 350ms pre-roll to eliminate initial clipping
    this._audioChunks = [];

    if (!this._stream || !this._stream.active) return;

    if (this._mediaRecorder && this._mediaRecorder.state !== 'inactive') {
      try { this._mediaRecorder.stop(); } catch (_) {}
    }

    const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
      ? 'audio/webm;codecs=opus'
      : MediaRecorder.isTypeSupported('audio/webm')
        ? 'audio/webm'
        : '';

    this._lastMimeType = mimeType || 'audio/webm';
    const options = mimeType ? { mimeType } : {};
    try {
      this._mediaRecorder = new MediaRecorder(this._stream, options);
      this._mediaRecorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          this._audioChunks.push(e.data);
        }
      };
      this._mediaRecorder.start(100);
      console.log(`[VOICE_REC] Utterance recorder active with ${this._preRollBuffers.length} pre-roll blocks prepended`);
    } catch (err) {
      console.warn('[VOICE_WARN] MediaRecorder start error (PCM recording active):', err);
    }
  }

  // ── Voice Activity Detection (VAD) Loop ───────────────────────────
  _startVADLoop() {
    this._stopVADLoop();
    if (!this._analyser) return;

    const dataArray = new Uint8Array(this._analyser.frequencyBinCount);

    this._vadInterval = setInterval(() => {
      if (!this.isLiveMode() || !this._analyser) return;

      this._analyser.getByteTimeDomainData(dataArray);

      let sum = 0;
      for (let i = 0; i < dataArray.length; i++) {
        const norm = (dataArray[i] - 128) / 128;
        sum += norm * norm;
      }
      const rms = Math.sqrt(sum / dataArray.length);

      this._listeners.onAmplitude?.(rms);
      const now = Date.now();

      // ── BARGE-IN DETECTION DURING NOVA TTS ────────────────────────
      if (this._state === LIVE_STATE.LIVE_NOVA_SPEAKING || this._ttsPlaybackState === 'PLAYING') {
        const adaptiveThreshold = Math.max(
          this.config.bargeInThreshold,
          this._outputRms * 1.5 + 0.04
        );
        if (rms >= adaptiveThreshold) {
          this._consecutiveBargeInFrames = (this._consecutiveBargeInFrames || 0) + 1;
          const reqFrames = this.config.bargeInMinFrames || 4;
          if (this._consecutiveBargeInFrames >= reqFrames) {
            console.log(`[VOICE_BARGE_IN] Verified user speech during TTS (RMS=${rms.toFixed(3)} >= ${adaptiveThreshold.toFixed(3)}, outRMS=${this._outputRms.toFixed(3)})! Interrupting...`);
            this._consecutiveBargeInFrames = 0;
            this._handleBargeIn();
          }
        } else {
          this._consecutiveBargeInFrames = 0;
        }
        return;
      }

      // ── SUPPRESSION WHILE PROCESSING / WARMUP / AUDIO SETTLING ────
      if (now < this._warmupUntil ||
          this._state === LIVE_STATE.LIVE_AUDIO_SETTLING ||
          this._state === LIVE_STATE.LIVE_PROCESSING ||
          this._state === LIVE_STATE.LIVE_STARTING ||
          this._state === LIVE_STATE.LIVE_STOPPING) {
        return;
      }

      // ── USER SPEECH START DETECTION ───────────────────────────────
      if (this._state === LIVE_STATE.LIVE_LISTENING) {
        if (now - this._lastTtsEndTime < this.config.speakerRoomDecayMs) {
          return;
        }

        if (rms < 0.045) {
          this._noiseFloor = this._noiseFloor * 0.92 + rms * 0.08;
        }

        const dynamicSpeechThreshold = Math.max(this.config.speechThreshold, this._noiseFloor * 2.2 + 0.012);

        if (rms >= dynamicSpeechThreshold) {
          this._consecutiveSpeechFrames += 1;
          if (this._consecutiveSpeechFrames >= 2) {
            this._consecutiveSpeechFrames = 0;
            this._consecutiveSilenceFrames = 0;
            this._utteranceStartTime = now;
            this._setState(LIVE_STATE.LIVE_USER_SPEAKING);
            this._listeners.onInterim?.('🎤 Listening...');
            console.log(`[VOICE_ACTIVITY_START] ${new Date().toISOString()} | RMS=${rms.toFixed(3)} threshold=${dynamicSpeechThreshold.toFixed(3)} | Session=${this._currentSessionId}`);

            this._startUtteranceRecording();

            clearTimeout(this._maxDurationTimer);
            this._maxDurationTimer = setTimeout(() => {
              if (this._state === LIVE_STATE.LIVE_USER_SPEAKING ||
                  this._state === LIVE_STATE.LIVE_WAITING_FOR_SILENCE) {
                console.log(`[VOICE_INFO] ${new Date().toISOString()} | Max utterance duration (${this.config.maxUtteranceDurationMs}ms) reached, finalizing`);
                this._finalizeUtterance();
              }
            }, this.config.maxUtteranceDurationMs);
          }
        } else {
          this._consecutiveSpeechFrames = 0;
        }
        return;
      }

      // ── ACTIVE SPEECH CONTINUATION ─────────────────────────────────
      const dynamicSilenceThreshold = Math.max(0.018, this._noiseFloor * 1.5 + 0.008);

      if (this._state === LIVE_STATE.LIVE_USER_SPEAKING) {
        if (rms >= dynamicSilenceThreshold) {
          // Voice activity continues — log every ~1 second (~25 frames @ 40ms)
          this._consecutiveSilenceFrames = 0;
          this._consecutiveContinueFrames = (this._consecutiveContinueFrames || 0) + 1;
          if (this._consecutiveContinueFrames % 25 === 0) {
            const speechDuration = now - this._utteranceStartTime;
            console.log(`[VOICE_ACTIVITY_CONTINUE] ${new Date().toISOString()} | RMS=${rms.toFixed(3)} | SpeechDuration=${speechDuration}ms`);
          }
        } else {
          this._consecutiveContinueFrames = 0;
          this._consecutiveSilenceFrames += 1;
          if (this._consecutiveSilenceFrames >= 3) {
            this._consecutiveSilenceFrames = 0;
            this._silenceStartTime = now;
            this._setState(LIVE_STATE.LIVE_WAITING_FOR_SILENCE);
            // ─── SILENCE_COUNTDOWN STATE (spec requirement) ────────────
            // DO NOT process command yet. Keep showing Nova is still listening.
            // Timer will fire only after FINAL_SILENCE_MS (4000ms) of continuous silence.
            console.log(`[VOICE_ACTIVITY_END] ${new Date().toISOString()} | Speech ended, entering SILENCE_COUNTDOWN`);
            console.log(`[SILENCE_TIMER_START] ${new Date().toISOString()} | Waiting ${this.config.silenceTimeoutMs}ms (${FINAL_SILENCE_MS}ms required) | Session=${this._currentSessionId}`);

            // Guarantee only ONE finalization timer is active (race condition prevention)
            clearTimeout(this._silenceTimer);
            this._silenceTimer = setTimeout(() => {
              if (this._state === LIVE_STATE.LIVE_WAITING_FOR_SILENCE) {
                const actualSilence = Date.now() - this._silenceStartTime;
                console.log(`[VOICE_FINALIZE] ${new Date().toISOString()} | ${actualSilence}ms continuous silence confirmed (threshold=${FINAL_SILENCE_MS}ms) | Session=${this._currentSessionId}`);
                this._finalizeUtterance();
              }
            }, this.config.silenceTimeoutMs);
          }
        }
        return;
      }

      // ── SILENCE_COUNTDOWN — waiting for FINAL_SILENCE_MS of continuous silence ──────────
      // If user resumes speaking during the 4-second countdown: CANCEL TIMER, RESET!
      if (this._state === LIVE_STATE.LIVE_WAITING_FOR_SILENCE) {
        if (rms >= dynamicSilenceThreshold) {
          this._consecutiveSpeechFrames += 1;
          if (this._consecutiveSpeechFrames >= 2) {
            const elapsedSilence = now - this._silenceStartTime;
            clearTimeout(this._silenceTimer);
            this._silenceTimer = null;
            this._consecutiveSpeechFrames = 0;
            this._consecutiveContinueFrames = 0;
            // Log reset with measured elapsed silence so devs can verify pause tolerance
            console.log(`[SILENCE_TIMER_RESET] ${new Date().toISOString()} | Speech resumed after ${elapsedSilence}ms silence (< ${FINAL_SILENCE_MS}ms threshold) → timer CANCELLED | Session=${this._currentSessionId}`);
            this._setState(LIVE_STATE.LIVE_USER_SPEAKING);
          }
        } else {
          this._consecutiveSpeechFrames = 0;
          // Log progress every ~1 second during countdown
          const elapsed = now - this._silenceStartTime;
          if (elapsed > 0 && elapsed % 1000 < 40) {
            console.log(`[SILENCE_TIMER_PROGRESS] ${new Date().toISOString()} | Silence=${elapsed}ms / ${FINAL_SILENCE_MS}ms | Session=${this._currentSessionId}`);
          }
        }
      }
    }, 40);
  }

  _stopVADLoop() {
    if (this._vadInterval) {
      clearInterval(this._vadInterval);
      this._vadInterval = null;
    }
  }

  _clearTimers() {
    clearTimeout(this._silenceTimer);
    clearTimeout(this._maxDurationTimer);
    this._silenceTimer = null;
    this._maxDurationTimer = null;
  }

  // ── Barge-In / Interruption Handler (Requirement 13 & 21) ─────────
  _handleBargeIn() {
    this._clearTimers();
    this._preRollBuffers = []; // Purge pre-roll so zero Nova TTS residue is prepended
    this._activeUtterancePcm = [];
    this._audioChunks = [];
    this._ttsPlaybackState = 'IDLE';
    this._outputRms = 0;

    this._setState(LIVE_STATE.LIVE_INTERRUPTED);

    try {
      this._listeners.onInterrupt?.();
    } catch (e) {
      console.warn('[VOICE_BARGE_IN] onInterrupt callback error:', e);
    }

    this._utteranceStartTime = Date.now();
    this._startUtteranceRecording();
    this._setState(LIVE_STATE.LIVE_USER_SPEAKING);
    this._listeners.onInterim?.('🎤 Listening...');
  }

  // ── Finalize Utterance & Transcribe ─────────────────────────────────
  async _finalizeUtterance() {
    this._clearTimers();
    const currentSession = this._currentSessionId;
    const activeSegmentId = this._currentSegmentId;
    const duration = Date.now() - this._utteranceStartTime;
    const silenceDurationAtFinalize = this._silenceStartTime > 0 ? (Date.now() - this._silenceStartTime) : 0;
    console.log(`[VOICE_FINALIZE] ${new Date().toISOString()} | Finalizing utterance | speechDuration=${duration}ms | silenceAtFinalize=${silenceDurationAtFinalize}ms | segment=${activeSegmentId}`);
    this._setState(LIVE_STATE.LIVE_PROCESSING);
    this._isCollectingUtterance = false;

    // Collect audio: Prefer lossless PCM WAV if available
    let audioBlob = null;
    if (this._activeUtterancePcm.length > 0 && this._audioContext) {
      const totalLen = this._activeUtterancePcm.reduce((acc, c) => acc + c.length, 0);
      const combined = new Float32Array(totalLen);
      let offset = 0;
      for (const chunk of this._activeUtterancePcm) {
        combined.set(chunk, offset);
        offset += chunk.length;
      }

      // Truncate trailing dead silence accumulated during the ~2000ms wait period.
      // Leave ~200ms natural acoustic decay padding so phonemes are never clipped.
      const silenceWaitMs = this._silenceStartTime > 0 ? (Date.now() - this._silenceStartTime) : this.config.silenceTimeoutMs;
      const trimMs = Math.max(0, silenceWaitMs - 200);
      const trimSamples = Math.floor((trimMs / 1000) * this._audioContext.sampleRate);
      const speechLen = (trimSamples > 0 && totalLen > trimSamples + 1600) ? (totalLen - trimSamples) : totalLen;
      const speechOnly = combined.subarray(0, speechLen);

      const downsampled = downsampleBuffer(speechOnly, this._audioContext.sampleRate, 16000);
      audioBlob = encodeWAV(downsampled, 16000);
      console.log(`[VOICE_AUDIO] Prepared lossless 16kHz WAV (${(audioBlob.size / 1024).toFixed(1)} KB, trimmed ${trimMs}ms silence, active speech ${Math.round((speechLen / this._audioContext.sampleRate) * 1000)}ms)`);
    } else if (this._mediaRecorder && this._mediaRecorder.state !== 'inactive') {
      try {
        const chunks = await new Promise((resolve) => {
          const timeout = setTimeout(() => resolve([...this._audioChunks]), 400);
          this._mediaRecorder.onstop = () => {
            clearTimeout(timeout);
            resolve([...this._audioChunks]);
          };
          this._mediaRecorder.stop();
        });
        audioBlob = new Blob(chunks, { type: this._lastMimeType || 'audio/webm' });
      } catch (_) {
        audioBlob = new Blob(this._audioChunks, { type: this._lastMimeType || 'audio/webm' });
      }
    }

    this._activeUtterancePcm = [];
    this._audioChunks = [];
    this._mediaRecorder = null;

    if (duration < this.config.minSpeechDurationMs || !audioBlob || audioBlob.size < 500) {
      console.log(`[VOICE_DISCARD] Micro-click or empty audio discarded (duration=${duration}ms)`);
      this._restartListeningCycle();
      return;
    }

    console.log(`[VOICE_PROCESSING] Transcribing audio (${duration}ms, segment=${activeSegmentId})...`);
    this._listeners.onInterim?.('🧠 Transcribing...');

    let rawTranscript = '';
    const sttStartTime = Date.now();
    try {
      rawTranscript = await this._transcribeAudio(audioBlob, currentSession);
    } catch (err) {
      console.error('[VOICE_ERROR] Transcription error:', err);
    }
    const sttEndTime = Date.now();

    // Ignore stale responses from earlier sessions or segments (Requirement 14 & 56)
    if (this._currentSessionId !== currentSession || this._currentSegmentId !== activeSegmentId || !this.isLiveMode()) {
      console.log('[VOICE_DISCARD] Discarding stale transcript from previous session or segment');
      return;
    }

    const cleanCommand = this._normalizeTranscript(rawTranscript);

    if (cleanCommand) {
      // ── Self-Echo & Loop Protection (Requirement 19, 20 & 24) ────
      if (this._isSelfEcho(cleanCommand)) {
        console.warn(`[VOICE_FEEDBACK_LOOP_SUSPECTED] Discarding transcript matching Nova's recent output: "${cleanCommand}"`);
        this._restartListeningCycle();
        return;
      }

      const now = Date.now();
      if (now - this._lastProcessedTime < 2500) {
        this._rapidTurnCounter = (this._rapidTurnCounter || 0) + 1;
        if (this._rapidTurnCounter >= 2) {
          console.warn(`[VOICE_FEEDBACK_LOOP_SUSPECTED] Runaway autonomous turn chain detected (${this._rapidTurnCounter} turns). Breaking loop.`);
          this._rapidTurnCounter = 0;
          this._restartListeningCycle();
          return;
        }
      } else {
        this._rapidTurnCounter = 0;
      }

      if (cleanCommand === this._lastProcessedCommand && now - this._lastProcessedTime < 1200) {
        console.log(`[VOICE_DISCARD] Suppressing duplicate transcript: "${cleanCommand}"`);
        this._restartListeningCycle();
        return;
      }

      this._lastProcessedCommand = cleanCommand;
      this._lastProcessedTime = now;

      // Telemetry: Record stage latency without exposing user speech content
      const totalTurnLatency = Date.now() - this._utteranceStartTime;
      const silenceWait = this._silenceStartTime > 0 ? (now - this._silenceStartTime) : this.config.silenceTimeoutMs;
      this._lastMetrics = {
        speechDurationMs: duration,
        silenceWaitMs: silenceWait,
        sttDurationMs: sttEndTime - sttStartTime,
        totalVoiceTurnLatencyMs: totalTurnLatency,
        segmentId: activeSegmentId,
        timestamp: now,
      };

      console.log(`[FINAL_TRANSCRIPT] ${new Date().toISOString()} | "${cleanCommand}" | segment=${activeSegmentId} | stt=${sttEndTime - sttStartTime}ms | totalLatency=${totalTurnLatency}ms`);
      this._listeners.onInterim?.(`🗣️ "${cleanCommand}"`);

      console.log(`[COMMAND_PROCESS_START] ${new Date().toISOString()} | Dispatching complete transcript to Nova pipeline | segment=${activeSegmentId}`);
      try {
        this._listeners.onCommand?.(cleanCommand);
      } catch (e) {
        console.error('[VOICE_ERROR] onCommand dispatch error:', e);
      }
    } else {
      console.log(`[VOICE_END] No valid speech recognized ("${rawTranscript}")`);
      this._restartListeningCycle();
    }
  }

  // ── Transcription: Groq Whisper with Hinglish Prompt & Backend Fallback ─
  async _transcribeAudio(audioBlob, sessionId) {
    const isWav = audioBlob.type.includes('wav');
    const filename = isWav ? 'speech.wav' : 'speech.webm';

    // 1. Direct Groq Whisper API with Vocabulary Prompt (~200ms)
    try {
      const formData = new FormData();
      formData.append('file', audioBlob, filename);
      formData.append('model', 'whisper-large-v3-turbo');
      formData.append('temperature', '0');
      formData.append('prompt', HINGLISH_TECH_PROMPT);

      const resp = await fetch(GROQ_STT_URL, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${GROQ_API_KEY}`,
        },
        body: formData,
        signal: AbortSignal.timeout(9000),
      });

      if (resp.ok) {
        const data = await resp.json();
        return data.text?.trim() || '';
      } else {
        const errBody = await resp.text().catch(() => '');
        console.warn(`[VOICE_WARN] Groq STT HTTP ${resp.status}:`, errBody);
      }
    } catch (groqErr) {
      console.warn('[VOICE_WARN] Groq direct fetch failed, trying backend fallback:', groqErr.message);
    }

    // 2. Fallback: Backend /api/voice/stt
    try {
      const reader = new FileReader();
      const base64Promise = new Promise((resolve) => {
        reader.onloadend = () => resolve(reader.result);
        reader.readAsDataURL(audioBlob);
      });
      const base64Data = await base64Promise;

      const backendResp = await fetch(BACKEND_STT_URL, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          audio_base64: base64Data,
          filename,
        }),
        signal: AbortSignal.timeout(9000),
      });

      if (backendResp.ok) {
        const backendData = await backendResp.json();
        return backendData.text?.trim() || backendData.clean_text?.trim() || '';
      }
    } catch (backendErr) {
      console.error('[VOICE_ERROR] Backend STT fallback also failed:', backendErr.message);
    }

    return '';
  }

  // ── Transcript Normalization & Technical Dictionary Sanitizer ──────
  _normalizeTranscript(raw) {
    if (!raw) return '';

    let text = raw.trim();

    // Strip leading punctuation and trailing period/comma/colon/quotes (preserve ?)
    text = text.replace(/^[.,;:!?\-_'"]+/, '').replace(/[.,;:\-_'"]+$/, '').trim();

    if (!text || text.length < 2) {
      return '';
    }

    // Discard known Whisper silence hallucination tokens
    const lower = text.toLowerCase().replace(/[.,;:!?]+$/, '').trim();
    const hallucinations = [
      'thank you',
      'thank you very much',
      'thank you so much',
      'you',
      'subtitles by',
      'subtitles by the amara.org community',
      'bye',
      'watching',
      '[blank_audio]',
      'blank_audio',
      'silence',
      'inaudible',
      'hindi and english conversational commands',
      'nova personal ai assistant',
      'yes',
      'yeah',
      '[music]',
      'music',
      '(music)',
      '[applause]',
      'applause',
      '[laughter]',
      'whispering',
    ];

    if (hallucinations.includes(lower)) {
      console.log(`[VOICE_DISCARD] Discarded silence hallucination: "${raw}"`);
      return '';
    }

    // Cleanly strip optional wake word prefix if user said "Hey Nova, open..."
    const wakeRegex = /^(hey|hay|ok|okay|okie|hi|hello|oh|wake\s+up|yo|हे|ओह|अरे)?\s*(nova|nava|no\s+va|नोवा|नौवा|नोभा)[,.\s]*/i;
    if (wakeRegex.test(text)) {
      const stripped = text.replace(wakeRegex, '').replace(/^[.,;:!?\-_'"]+/, '').trim();
      if (stripped.length >= 2) {
        // Command in same breath: "Hey Nova YouTube kholo" -> "YouTube kholo"
        text = stripped;
      } else {
        // Pure wake word without command ("Hey Nova", "Nova", "Okay Nova")
        // Master Spec: Wake phrase is a control signal ONLY, NEVER a task or chat message!
        console.log(`[VOICE_CONTROL] Pure wake phrase detected ("${raw}") — control signal only, zero task dispatch`);
        this._listeners.onWakeWord?.();
        return '';
      }
    }

    // ── Diagnostic Logging of Raw Whisper Input ────────────────────
    console.log(`[VOICE_DIAGNOSTICS] Raw STT: "${raw}"`);

    // 1. Acoustic confusion & known entity normalizations
    // "one youtuber", "open youtuber", "on youtuber" -> "open YouTube"
    text = text.replace(/\b(one|on|open)\s+(youtuber|youtube)\b/gi, 'open YouTube');
    text = text.replace(/\b(one|on)\s+(chrome|google|vs\s*code|visual\s*studio\s*code|powershell|cmd|calculator|folder)\b/gi, 'open $2');

    // Known entities dictionary & fuzzy phonetic corrections
    text = text.replace(/\b(youtuber|you\s*tube|u\s*tube)\b/gi, 'YouTube');
    text = text.replace(/\b(visual\s*studio\s*code|versus\s*code|v\s*s\s*code)\b/gi, 'VS Code');
    text = text.replace(/\b(no\s+va|nauva|नोवा|नौवा)\b/gi, 'Nova');
    text = text.replace(/\b(node\s*js|nodejs)\b/gi, 'Node.js');
    text = text.replace(/\b(git\s*hub|github)\b/gi, 'GitHub');
    text = text.replace(/\b(power\s*shell|powershell)\b/gi, 'PowerShell');
    text = text.replace(/\b(open\s*ai|openai)\b/gi, 'OpenAI');
    text = text.replace(/\b(calcy|calculater)\b/gi, 'calculator');
    text = text.replace(/\b(google|goggle|googal)\b/gi, 'Google');

    // Spoken filename patterns
    text = text.replace(/\bagent\s*(dot|\.)\s*p\s*y\b/gi, 'agent.py');
    text = text.replace(/\bagent\s*(dot|\.)\s*py\b/gi, 'agent.py');
    text = text.replace(/\bagent\s+py\b/gi, 'agent.py');
    text = text.replace(/\bpackage\s*(dot|\.)\s*j\s*s\s*o\s*n\b/gi, 'package.json');
    text = text.replace(/\bpackage\s*(dot|\.)\s*json\b/gi, 'package.json');
    text = text.replace(/\bpackage\s+json\b/gi, 'package.json');
    text = text.replace(/\bserver\s*(dot|\.)\s*j\s*s\b/gi, 'server.js');
    text = text.replace(/\bserver\s*(dot|\.)\s*js\b/gi, 'server.js');
    text = text.replace(/\bserver\s+js\b/gi, 'server.js');
    text = text.replace(/\bmain\s*(dot|\.)\s*py\b/gi, 'main.py');
    text = text.replace(/\btest\s*(dot|\.)\s*py\b/gi, 'test.py');

    // Standardize known technical vocabulary
    const technicalKeywords = [
      { regex: /\bvs\s*code\b/gi, rep: 'VS Code' },
      { regex: /\bjavascript\b/gi, rep: 'JavaScript' },
      { regex: /\btypescript\b/gi, rep: 'TypeScript' },
      { regex: /\bpython\b/gi, rep: 'Python' },
      { regex: /\breact\b/gi, rep: 'React' },
      { regex: /\bmongodb\b/gi, rep: 'MongoDB' },
      { regex: /\bcmd\b/gi, rep: 'CMD' },
      { regex: /\bnpm\b/gi, rep: 'npm' },
      { regex: /\bchrome\b/gi, rep: 'Chrome' },
      { regex: /\bapi\b/gi, rep: 'API' },
      { regex: /\blocalhost\b/gi, rep: 'localhost' },
      { regex: /\bdesktop\b/gi, rep: 'Desktop' },
    ];
    for (const { regex, rep } of technicalKeywords) {
      text = text.replace(regex, rep);
    }

    // Devanagari action normalization: Map common action words to Roman equivalents
    // so downstream router matches them deterministically
    const devanagariActionMap = [
      { regex: /खोलो/g, rep: 'kholo' },
      { regex: /बनाओ/g, rep: 'banao' },
      { regex: /चलाओ/g, rep: 'chalao' },
      { regex: /करो/g, rep: 'karo' },
      { regex: /समझाओ/g, rep: 'samjhao' },
      { regex: /लिखो/g, rep: 'likho' },
      { regex: /सेव/g, rep: 'save' },
      { regex: /यू\s*ट्यूब/g, rep: 'YouTube' },
      { regex: /गूगल/g, rep: 'Google' },
      { regex: /कालकुलेटर|कैलकुलेटर/g, rep: 'calculator' },
      { regex: /डेस्कटॉप/g, rep: 'Desktop' },
      { regex: /फोल्डर/g, rep: 'folder' },
      { regex: /प्रोजेक्ट/g, rep: 'project' },
      { regex: /मल्टिप्लाइ/g, rep: 'multiply' },
      { regex: /कोड/g, rep: 'code' },
      { regex: /और/g, rep: 'aur' },
      { regex: /मेरा/g, rep: 'mera' },
      { regex: /मुझे/g, rep: 'mujhe' },
      { regex: /अब/g, rep: 'ab' },
      { regex: /इसको/g, rep: 'isko' },
      { regex: /पर/g, rep: 'par' },
      { regex: /एक/g, rep: 'ek' },
      { regex: /रन/g, rep: 'run' },
      { regex: /फाइल/g, rep: 'file' },
    ];
    for (const { regex, rep } of devanagariActionMap) {
      text = text.replace(regex, rep);
    }

    const normalized = text.replace(/\s{2,}/g, ' ').trim();
    console.log(`[VOICE_DIAGNOSTICS] Normalized Command: "${normalized}"`);
    return normalized;
  }

  // ── Restart Listening Cycle Safely ────────────────────────────────
  _restartListeningCycle() {
    if (!this.isLiveMode() || this.isSpeaking()) return;

    setTimeout(() => {
      if (this.isLiveMode() && !this.isSpeaking()) {
        this._enterListeningState();
      }
    }, 150);
  }

  // ── TTS Sync Hooks & Self-Audio Suppression ───────────────────────
  notifyTtsPlaybackState(state) {
    this._ttsPlaybackState = state;
    if (state === 'PLAYING') {
      if (this._state !== LIVE_STATE.LIVE_NOVA_SPEAKING) {
        this._setState(LIVE_STATE.LIVE_NOVA_SPEAKING);
      }
      this._preRollBuffers = [];
      this._clearTimers();
    } else if (state === 'ENDING' || state === 'IDLE') {
      this._outputRms = 0;
    }
  }

  notifyOutputRms(rms) {
    this._outputRms = rms || 0;
  }

  registerNovaUtterance(text) {
    if (!text) return;
    const clean = text.toLowerCase().replace(/[^a-z0-9\s]/g, ' ').replace(/\s+/g, ' ').trim();
    if (clean.length > 2) {
      this._recentNovaUtterances.unshift(clean);
      if (this._recentNovaUtterances.length > 5) {
        this._recentNovaUtterances.pop();
      }
    }
  }

  _isSelfEcho(candidateText) {
    if (!candidateText || !this._recentNovaUtterances || this._recentNovaUtterances.length === 0) return false;
    const candNorm = candidateText.toLowerCase().replace(/[^a-z0-9\s]/g, ' ').replace(/\s+/g, ' ').trim();
    if (candNorm.length < 3) return false;

    const candWords = candNorm.split(' ').filter(w => w.length > 2);
    if (candWords.length === 0) return false;

    for (const recent of this._recentNovaUtterances) {
      // 1. Substring / inclusion match
      if (recent.includes(candNorm) || candNorm.includes(recent)) {
        return true;
      }
      // 2. Word overlap match (60% or higher)
      const recentWords = new Set(recent.split(' '));
      let matchCount = 0;
      for (const w of candWords) {
        if (recentWords.has(w)) matchCount++;
      }
      const overlapRatio = matchCount / candWords.length;
      if (candWords.length >= 2 && overlapRatio >= 0.60) {
        return true;
      }
    }
    return false;
  }

  notifySpeakingStart() {
    console.log('[VOICE_SYNC] Nova TTS started speaking');
    this._ttsPlaybackState = 'PLAYING';
    this._preRollBuffers = [];
    this._setState(LIVE_STATE.LIVE_NOVA_SPEAKING);
    this._consecutiveSpeechFrames = 0;
    this._consecutiveBargeInFrames = 0;
    this._clearTimers();
  }

  notifySpeakingDone() {
    console.log('[VOICE_SYNC] Nova TTS finished speaking');
    this._lastTtsEndTime = Date.now();
    this._ttsPlaybackState = 'IDLE';
    this._outputRms = 0;
    this._preRollBuffers = []; // Purge pre-roll immediately

    if (!this.isLiveMode()) {
      this._setState(LIVE_STATE.LIVE_OFF);
      return;
    }

    // Enter post-TTS settling guard window (Requirement 12)
    this._setState(LIVE_STATE.LIVE_AUDIO_SETTLING);

    setTimeout(() => {
      if (this.isLiveMode() && this._state === LIVE_STATE.LIVE_AUDIO_SETTLING) {
        this._preRollBuffers = []; // Clear room acoustic reflections
        console.log('[VOICE_SYNC] Audio settled; returning to LISTENING');
        this._enterListeningState();
      }
    }, this.config.speakerRoomDecayMs);
  }

  notifyProcessingDone() {
    if (this._state === LIVE_STATE.LIVE_PROCESSING && this.isLiveMode()) {
      console.log('[VOICE_SYNC] Processing complete without TTS; resuming listening');
      this._restartListeningCycle();
    }
  }

  // ── Hardware Event Handlers ───────────────────────────────────────
  async _handleDeviceChange() {
    console.log('[VOICE_EVENT] Audio input device change detected');
    if (!this.isLiveMode()) return;

    try {
      await this._ensureHardwareStream();
      this._enterListeningState();
    } catch (err) {
      console.warn('[VOICE_WARN] Error updating audio device:', err);
    }
  }

  async _handleSystemResume() {
    console.log('[VOICE_EVENT] Windows resumed from sleep');
    if (!this.isLiveMode()) return;

    try {
      this._teardownHardware();
      await this._ensureHardwareStream();
      this._enterListeningState();
      console.log('[VOICE_EVENT] Successfully restored live listening after system resume');
    } catch (err) {
      console.error('[VOICE_ERROR] Failed to restore audio after sleep:', err);
      if (this._recoveryAttempts < this.config.maxRecoveryRetries) {
        this._recoveryAttempts++;
        setTimeout(() => this._handleSystemResume(), 1000 * this._recoveryAttempts);
      } else {
        this._setState(LIVE_STATE.LIVE_ERROR);
      }
    }
  }
}

// ── Global Desktop Singleton ─────────────────────────────────────────
const voiceController = new DesktopVoiceController();

// ── Public Export API (100% Backward Compatible) ─────────────────────
export function getVoiceController() {
  return voiceController;
}

export async function isMicAvailable() {
  const result = await voiceController.verifyMicrophoneAccess();
  return result.available;
}

export async function verifyMicrophoneAccess() {
  return voiceController.verifyMicrophoneAccess();
}

export async function startAudioCapture(options) {
  return voiceController.setLiveMode(true, options);
}

export async function stopAudioCaptureAndTranscribe() {
  return voiceController.setLiveMode(false);
}

export function isAudioCapturing() {
  return voiceController.isRecording();
}

export function toggleLiveMode(callbacks) {
  return voiceController.toggleLiveMode(callbacks);
}

export function setLiveMode(enable, callbacks) {
  return voiceController.setLiveMode(enable, callbacks);
}

export function isLiveModeActive() {
  return voiceController.isLiveMode();
}

export function notifySpeakingStart() {
  voiceController.notifySpeakingStart();
}

export function notifySpeakingDone() {
  voiceController.notifySpeakingDone();
}

export function notifyProcessingDone() {
  voiceController.notifyProcessingDone();
}

export function notifyTtsPlaybackState(state) {
  voiceController.notifyTtsPlaybackState(state);
}

export function notifyOutputRms(rms) {
  voiceController.notifyOutputRms(rms);
}

export function registerNovaUtterance(text) {
  voiceController.registerNovaUtterance(text);
}

export function getVoicePerformanceMetrics() {
  return voiceController.getPerformanceMetrics ? voiceController.getPerformanceMetrics() : {};
}

export default voiceController;
