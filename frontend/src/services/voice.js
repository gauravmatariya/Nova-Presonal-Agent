/**
 * NOVA Voice Service v5 — Perfect Voice System
 * ═══════════════════════════════════════════════════════════════
 *
 * Architecture:
 *   1. Primary: ElevenLabs via backend /api/tts endpoint
 *   2. Fallback: Browser SpeechSynthesis (if backend fails)
 *
 * Rules:
 *   - ONLY speaks full sentences (no streaming/chunking)
 *   - Single audio output at a time
 *   - Clean state: IDLE → SPEAKING → IDLE
 *   - Debug logs at every stage
 */

const BACKEND = `http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}`;

// ── Text cleaner — strip markdown/emoji noise before speaking ─────
function cleanForSpeech(text) {
  return text
    .split('\n')
    .filter(l => {
      const s = l.trim();
      return s &&
        !s.startsWith('http') &&
        !s.startsWith('📋') &&
        !s.startsWith('💡') &&
        !s.startsWith('🔗');
    })
    .join(' ')
    // Remove emoji
    .replace(/[\u{1F600}-\u{1F64F}]/gu, '')
    .replace(/[\u{1F300}-\u{1F5FF}]/gu, '')
    .replace(/[\u{1F680}-\u{1F6FF}]/gu, '')
    .replace(/[\u{1F1E0}-\u{1F1FF}]/gu, '')
    .replace(/[\u{2600}-\u{26FF}]/gu, '')
    .replace(/[\u{2700}-\u{27BF}]/gu, '')
    // Remove markdown formatting
    .replace(/\*\*/g, '').replace(/[#*_`~]/g, '')
    // Remove action tags like [ACTION:...]
    .replace(/\[ACTION:[^\]]*\]/g, '')
    // Normalize whitespace
    .replace(/\s{2,}/g, ' ')
    .trim();
}

export const FORBIDDEN_MALE_NAMES = [
  'david', 'male', 'mark', 'george', 'hemant', 'ravi',
  'sean', 'stefan', 'richard', 'james', 'echo', 'fable', 'onyx', 'p236'
];

export function isFemaleVoice(voiceOrName) {
  if (!voiceOrName) return false;
  const name = (typeof voiceOrName === 'string' ? voiceOrName : (voiceOrName.name || '')).toLowerCase();
  if (FORBIDDEN_MALE_NAMES.some(f => name.includes(f))) return false;
  const femaleKeywords = [
    'female', 'zira', 'swara', 'heera', 'kalpana', 'neerja',
    'jenny', 'aria', 'samantha', 'hazel', 'karen', 'victoria', 'veena', 'siri'
  ];
  return femaleKeywords.some(f => name.includes(f));
}

class NovaTTS {
  constructor(config = {}) {
    this.voice = config.openai_voice || config.voice_name || 'nova';
    this.model = config.openai_model || 'tts-1-hd';
    this.speed = parseFloat(config.speed) || 1.0;
    this._stopped = false;
    this._audioCtx = null;
    this._source   = null;
    this._ampTimer = null;
    this._analyser = null;
    this._currentAbort = null;
    this._isSpeaking = false;
  }

  get isSpeaking() {
    return this._isSpeaking;
  }

  /**
   * Speak a complete text response.
   * This is the ONLY entry point for producing speech.
   * Caller must call stop() BEFORE calling speak() if needed.
   */
  async speak(text, { onStart, onEnd, onAmplitude } = {}) {
    // Fresh state for this speech attempt
    this._stopped = false;

    const cleanText = cleanForSpeech(text).slice(0, 800);  // Match backend TTS limit
    if (!cleanText) {
      console.log('[NOVA TTS] Empty text after cleaning, skipping');
      onEnd?.();
      return;
    }

    console.log('[NOVA TTS] Speaking:', cleanText.slice(0, 80) + (cleanText.length > 80 ? '...' : ''));

    // Delegate to canonical Nova Desktop Voice Manager if in Electron
    if (typeof window !== 'undefined' && window.electronAPI && typeof window.electronAPI.speak === 'function') {
      try {
        this._isSpeaking = true;
        onStart?.();
        this._ampTimer = setInterval(() => {
          if (!this._isSpeaking) return;
          onAmplitude?.(0.3 + Math.random() * 0.45);
        }, 50);

        await window.electronAPI.speak(cleanText);

        clearInterval(this._ampTimer);
        this._ampTimer = null;
        onAmplitude?.(0);
        this._isSpeaking = false;
        onEnd?.();
        return;
      } catch (ipcErr) {
        console.warn('[NOVA TTS] Electron speak IPC failed, falling back:', ipcErr);
        clearInterval(this._ampTimer);
        this._ampTimer = null;
        onAmplitude?.(0);
      }
    }

    // Try backend TTS (canonical voice)
    const backendOk = await this._speakViaBackend(cleanText, { onStart, onEnd, onAmplitude });
    if (!backendOk && !this._stopped) {
      console.warn('[NOVA TTS] Backend failed — safe silence (zero alternate voice fallback to enforce single voice identity)');
      onEnd?.();
    }
  }

  /**
   * Try speaking via backend /api/tts (ElevenLabs/OpenAI).
   * Returns true if successful, false if failed.
   */
  async _speakViaBackend(cleanText, { onStart, onEnd, onAmplitude } = {}) {
    try {
      const controller = new AbortController();
      this._currentAbort = controller;

      console.log('[NOVA TTS] Fetching audio from backend...');
      const res = await fetch(`${BACKEND}/api/tts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text: cleanText,
          voice: this.voice,
          model: this.model,
          speed: this.speed,
        }),
        signal: controller.signal,
      });

      if (!res.ok) {
        const errText = await res.text().catch(() => 'unknown');
        console.warn('[NOVA TTS] Backend error:', res.status, errText);
        return false; // signal fallback
      }

      if (this._stopped) { onEnd?.(); return true; }

      const arrayBuffer = await res.arrayBuffer();
      if (this._stopped) { onEnd?.(); return true; }

      console.log('[NOVA TTS] Audio received from backend:', (arrayBuffer.byteLength / 1024).toFixed(1), 'KB');

      // ── Decode + play with Web Audio API ─────────────────────
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      this._audioCtx = new AudioContext();

      const audioBuffer = await this._audioCtx.decodeAudioData(arrayBuffer);
      console.log('[NOVA TTS] Audio decoded, duration:', audioBuffer.duration.toFixed(2) + 's');

      if (this._stopped) { this._audioCtx.close(); onEnd?.(); return true; }

      // Analyser for real amplitude data
      this._analyser = this._audioCtx.createAnalyser();
      this._analyser.fftSize = 256;
      this._analyser.smoothingTimeConstant = 0.8;
      const dataArray = new Uint8Array(this._analyser.frequencyBinCount);

      this._source = this._audioCtx.createBufferSource();
      this._source.buffer = audioBuffer;
      this._source.connect(this._analyser);
      this._analyser.connect(this._audioCtx.destination);

      // Poll amplitude for core animation
      this._ampTimer = setInterval(() => {
        if (!this._analyser) return;
        this._analyser.getByteFrequencyData(dataArray);
        const avg = dataArray.reduce((a, b) => a + b, 0) / dataArray.length;
        const normalized = Math.min(1, avg / 128);
        onAmplitude?.(normalized);
      }, 50);

      this._isSpeaking = true;
      onStart?.();
      console.log('[NOVA TTS] ▶ Playback started (backend audio)');

      // Ensure context is running (fixes browser autoplay policy blocking)
      if (this._audioCtx.state === 'suspended') {
        try {
          await this._audioCtx.resume();
        } catch (e) {
          console.warn('[NOVA TTS] AudioContext resume failed:', e);
        }
      }

      await new Promise((resolve) => {
        this._source.onended = () => {
          console.log('[NOVA TTS] ■ Playback complete (backend audio)');
          clearInterval(this._ampTimer);
          onAmplitude?.(0);
          this._audioCtx?.close().catch(() => {});
          this._audioCtx = null;
          this._source   = null;
          this._analyser = null;
          this._isSpeaking = false;
          onEnd?.();
          resolve();
        };
        this._source.start(0);
      });

      return true; // success

    } catch (err) {
      if (err.name === 'AbortError') {
        console.log('[NOVA TTS] Speech aborted (user interrupt)');
        this._isSpeaking = false;
        onEnd?.();
        return true; // intentional stop, don't fallback
      }

      console.warn('[NOVA TTS] Backend speak failed:', err.message);
      clearInterval(this._ampTimer);
      onAmplitude?.(0);
      this._audioCtx?.close().catch(() => {});
      this._audioCtx = null;
      this._isSpeaking = false;
      return false; // signal fallback
    }
  }

  /**
   * Fallback: speak via browser SpeechSynthesis.
   * Used when backend TTS is unavailable.
   */
  async _speakViaBrowser(text, { onStart, onEnd, onAmplitude } = {}) {
    if (!window.speechSynthesis) {
      console.warn('[NOVA TTS] No browser speech synthesis available');
      onEnd?.();
      return;
    }

    console.log('[NOVA TTS] Using browser TTS fallback');

    return new Promise((resolve) => {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text.slice(0, 500));

      const detectedLang = _detectIndianLang(text);
      const voices = window.speechSynthesis.getVoices();

      // Strictly filter out forbidden male voices
      const eligibleFemaleVoices = voices.filter(v => isFemaleVoice(v));

      let voice = null;
      let rate = 0.72;       // Slower = sweeter, more natural
      const pitch = 1.15;    // Slightly higher = softer/warmer

      if (detectedLang === 'hi') {
        voice = eligibleFemaleVoices.find(v => (v.lang === 'hi-IN' || v.lang?.startsWith('hi')) && (v.name.toLowerCase().includes('female') || v.name.toLowerCase().includes('swara') || v.name.toLowerCase().includes('kalpana') || v.name.toLowerCase().includes('heera'))) ||
                eligibleFemaleVoices.find(v => v.name.toLowerCase().includes('swara') || v.name.toLowerCase().includes('heera'));
        u.lang = 'hi-IN';
        rate = 0.72;
      } else if (detectedLang === 'gu') {
        voice = eligibleFemaleVoices.find(v => (v.lang === 'gu-IN' || v.lang?.startsWith('gu')) && v.name.toLowerCase().includes('female')) ||
                eligibleFemaleVoices.find(v => (v.lang === 'hi-IN' || v.name.toLowerCase().includes('swara')));
        u.lang = 'gu-IN';
        rate = 0.72;
      }

      if (!voice) {
        // Prefer verified female voices
        const PREFERRED_FEMALE = [
          'Microsoft Zira Desktop',
          'Microsoft Zira',
          'Google UK English Female',
          'Google हिन्दी',
          'Samantha',
          'Microsoft Jenny Online (Natural)',
          'Microsoft Neerja Online (Natural)',
          'Microsoft Hazel',
          'Karen', 'Moira', 'Tessa',
          'Victoria',
        ];
        voice = PREFERRED_FEMALE.reduce((found, name) =>
          found || eligibleFemaleVoices.find(v => v.name.includes(name)), null
        ) || eligibleFemaleVoices.find(v => v.name.toLowerCase().includes('female'));
      }

      // HARD ASSERTION: Never speak if no verified female voice exists (prevents male fallback)
      if (!voice) {
        console.error('[NOVA TTS AUDIT] NO_VALID_FEMALE_VOICE_AVAILABLE — Aborting browser speech to prevent male voice output');
        onEnd?.();
        resolve();
        return;
      }

      console.log(`[NOVA TTS AUDIT] Selected verified female voice: ${voice.name} | Gender: FEMALE`);
      u.voice = voice;
      u.rate  = rate;
      u.pitch = pitch;

      let ampInterval;
      u.onstart = () => {
        console.log('[NOVA TTS] ▶ Playback started (browser TTS)');
        this._isSpeaking = true;
        onStart?.();
        ampInterval = setInterval(() => {
          onAmplitude?.(0.3 + Math.random() * 0.5);
        }, 60);
      };

      const finish = () => {
        clearInterval(ampInterval);
        onAmplitude?.(0);
        this._isSpeaking = false;
        onEnd?.();
        resolve();
      };

      u.onend = () => {
        console.log('[NOVA TTS] ■ Playback complete (browser TTS)');
        finish();
      };
      u.onerror = (e) => {
        console.warn('[NOVA TTS] Browser TTS error:', e?.error);
        finish();
      };

      window.speechSynthesis.speak(u);
    });
  }

  /**
   * INSTANT STOP — kills all audio, frees resources.
   * Call this before speak() to cancel previous speech.
   */
  stop() {
    this._stopped = true;
    this._isSpeaking = false;

    // Halt Desktop Canonical Voice Manager if in Electron
    if (typeof window !== 'undefined' && window.electronAPI && typeof window.electronAPI.stopSpeech === 'function') {
      try { window.electronAPI.stopSpeech(); } catch (_) {}
    }

    // Cancel any in-flight TTS fetch
    if (this._currentAbort) {
      try { this._currentAbort.abort(); } catch { /* ignore */ }
      this._currentAbort = null;
    }

    clearInterval(this._ampTimer);
    this._ampTimer = null;

    if (this._source) {
      try { this._source.stop(); } catch { /* already stopped */ }
      this._source = null;
    }

    if (this._audioCtx) {
      this._audioCtx.close().catch(() => {});
      this._audioCtx = null;
    }

    this._analyser = null;

    // Also cancel any in-flight browser synthesis
    window.speechSynthesis?.cancel();
  }
}

// ── Language detection for browser TTS voice selection ─────────────
function _detectIndianLang(text) {
  if (/[\u0900-\u097F]/.test(text)) return 'hi';
  if (/[\u0A80-\u0AFF]/.test(text)) return 'gu';
  const hindiWords = /\b(karo|hai|hoon|karti|kya|kaise|acha|achha|nahi|mein|tum|aap|haan|mujhe|abhi|yeh|woh|aur|lekin|bohot|bahut|rahi|raha)\b/i;
  if (hindiWords.test(text)) return 'hi';
  const gujWords = /\b(chhe|chhu|che|shaku|tamara|tamne|kari|joie|badhu|kem|shu|tame|madad|aavi|aave)\b/i;
  if (gujWords.test(text)) return 'gu';
  return 'en';
}

// ── Singleton factory ─────────────────────────────────────────────
let _instance = null;

export function getNovaTTS(config = {}) {
  if (!_instance) {
    _instance = new NovaTTS(config);
  }
  return _instance;
}

export function resetTTS() { _instance = null; }
export function getTTS(config = {}) { return getNovaTTS(config); }

// ── Browser STT (unchanged) ────────────────────────────────────────
export class BrowserSTT {
  constructor(config = {}) {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) { this.supported = false; return; }
    this.supported = true;
    this._rec = new SpeechRec();
    this._rec.continuous     = config.continuous || false;
    this._rec.interimResults = true;
    this._rec.lang           = config.language || 'en-IN';
  }
  onResult(fn) { if (this._rec) this._rec.onresult = fn; }
  onEnd(fn)    { if (this._rec) this._rec.onend    = fn; }
  onError(fn)  { if (this._rec) this._rec.onerror  = fn; }
  start() { this._rec?.start(); }
  stop()  { this._rec?.stop(); }
}
