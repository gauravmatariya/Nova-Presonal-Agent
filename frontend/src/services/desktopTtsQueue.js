/**
 * High-Performance Desktop Pre-Buffered Streaming TTS Queue
 * ═══════════════════════════════════════════════════════════════════
 * Provides continuous, gapless speech output for Nova Desktop (Nova.exe).
 *
 * Key Architecture:
 *   1. Persistent AudioContext: Reused across all sentences; zero driver re-initialization pops.
 *   2. Parallel Pre-Buffering: While Sentence 1 is playing, Sentence 2 & 3 are already
 *      being fetched from /api/tts and decoded into in-memory AudioBuffers in parallel.
 *   3. Zero-Gap Chaining: Sentence 2 starts playback immediately (<5ms) when Sentence 1 ends.
 *   4. Instant Barge-In Abort: Immediately halts playing audio, aborts pending network
 *      fetches via AbortController, and clears the queue.
 *   5. Lip-Sync & Avatar Emotion Sync: Real-time amplitude metering via AnalyserNode.
 */

const BACKEND = `http://127.0.0.1:${globalThis.novaDesktop?.localPort || 8000}`;

function cleanTextForTTS(text) {
  if (!text) return '';
  let cleaned = text
    .split('\n')
    .filter((l) => {
      const s = l.trim();
      return (
        s &&
        !s.startsWith('http') &&
        !s.startsWith('📋') &&
        !s.startsWith('💡') &&
        !s.startsWith('🔗')
      );
    })
    .join(' ')
    .replace(/[\u{1F600}-\u{1F64F}]/gu, '')
    .replace(/[\u{1F300}-\u{1F5FF}]/gu, '')
    .replace(/[\u{1F680}-\u{1F6FF}]/gu, '')
    .replace(/[\u{1F1E0}-\u{1F1FF}]/gu, '')
    .replace(/[\u{2600}-\u{26FF}]/gu, '')
    .replace(/[\u{2700}-\u{27BF}]/gu, '')
    .replace(/\*\*/g, '')
    .replace(/[#*_`~]/g, '')
    .replace(/\[ACTION:[^\]]*\]/g, '')
    .replace(/\bVS Code\b/gi, 'Visual Studio Code')
    .replace(/\bAPI\b/g, 'A P I')
    .replace(/\bURL\b/g, 'U R L')
    .replace(/\bCMD\b/g, 'C M D')
    .replace(/\s{2,}/g, ' ')
    .trim();
  return cleaned;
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

export class DesktopTTSQueue {
  constructor(options = {}) {
    this.options = options;
    this._audioCtx = null;
    this._analyser = null;
    this._currentSource = null;
    this._ampInterval = null;

    this._queue = []; // Array of { id, text, emotion, promise, audioBuffer, abortCtrl, cancelled }
    this._itemCounter = 0;
    this._isPlaying = false;
    this._isStreamDone = false;
    this._isStopped = false;

    this._callbacks = {
      onStart: null,
      onEnd: null,
      onAmplitude: null,
      onSentenceStart: null,
    };
    this._voiceController = null;
  }

  setVoiceController(vc) {
    this._voiceController = vc;
  }

  _getVoiceController() {
    if (this._voiceController) return this._voiceController;
    if (typeof window !== 'undefined' && window.__novaVoiceController) {
      this._voiceController = window.__novaVoiceController;
      return this._voiceController;
    }
    return null;
  }

  _getAudioContext() {
    if (!this._audioCtx || this._audioCtx.state === 'closed') {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      this._audioCtx = new AudioCtx();
      this._analyser = this._audioCtx.createAnalyser();
      this._analyser.fftSize = 256;
      this._analyser.smoothingTimeConstant = 0.8;
      this._analyser.connect(this._audioCtx.destination);
    }
    if (this._audioCtx.state === 'suspended') {
      this._audioCtx.resume().catch(() => {});
    }
    return this._audioCtx;
  }

  startSession(callbacks = {}) {
    this.stop();
    this._isStopped = false;
    this._isStreamDone = false;
    this._queue = [];
    this._callbacks = { ...this._callbacks, ...callbacks };
    // Audio may be unavailable on a new installation. Keep text streaming
    // usable and allow the normal per-clip decode path to retry.
    try { this._getAudioContext(); } catch { this._audioCtx = null; }
  }

  enqueue(rawSentence, emotion = 'neutral') {
    if (this._isStopped) return;

    const cleaned = cleanTextForTTS(rawSentence);
    if (!cleaned || cleaned.length < 2) return;

    const itemId = ++this._itemCounter;
    const abortCtrl = new AbortController();

    const queueItem = {
      id: itemId,
      text: cleaned,
      emotion,
      abortCtrl,
      audioBuffer: null,
      cancelled: false,
      promise: null,
    };

    // Pre-buffer immediately in background
    queueItem.promise = this._fetchAndDecode(queueItem);
    this._queue.push(queueItem);

    console.log(`[DESKTOP_TTS_QUEUE] Enqueued chunk #${itemId} (${cleaned.length} chars). Total queue: ${this._queue.length}`);

    if (!this._isPlaying) {
      this._playNext();
    }
  }

  setStreamComplete() {
    this._isStreamDone = true;
    console.log('[DESKTOP_TTS_QUEUE] Stream completed by LLM. Awaiting queue drain...');
    if (!this._isPlaying && this._queue.length === 0) {
      this._finishSession();
    }
  }

  async _fetchAndDecode(item) {
    const fetchStart = Date.now();
    try {
      // 15-second timeout for high-quality Indian neural Edge-TTS
      const fetchSignal = AbortSignal.any && AbortSignal.timeout
        ? AbortSignal.any([AbortSignal.timeout(15000), item.abortCtrl.signal])
        : item.abortCtrl.signal;

      const res = await fetch(`${BACKEND}/api/tts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text: item.text,
          voice: this.options.voice || 'nova',
          model: this.options.model || 'tts-1',
          speed: this.options.speed || 1.0,
        }),
        signal: fetchSignal,
      });

      if (!res.ok) {
        throw new Error(`TTS HTTP ${res.status}`);
      }

      if (item.cancelled || this._isStopped) return null;

      const arrayBuffer = await res.arrayBuffer();
      if (item.cancelled || this._isStopped) return null;

      const ctx = this._getAudioContext();
      const decodedBuffer = await ctx.decodeAudioData(arrayBuffer);

      item.audioBuffer = decodedBuffer;
      const readyTime = Date.now();
      console.log(`[DESKTOP_TTS_QUEUE] Pre-buffered chunk #${item.id} via backend (${decodedBuffer.duration.toFixed(2)}s, took ${readyTime - fetchStart}ms)`);
      return decodedBuffer;
    } catch (err) {
      if (err.name === 'AbortError' || item.cancelled) {
        return null;
      }
      console.warn(`[DESKTOP_TTS_QUEUE] Backend fetch error for #${item.id} (${err.message}) — safe skip (zero alternate voice fallback)`);
      return null;
    }
  }

  async _playNext() {
    if (this._isStopped) return;

    if (this._queue.length === 0) {
      this._isPlaying = false;
      if (this._isStreamDone) {
        this._finishSession();
      }
      return;
    }

    this._isPlaying = true;

    const current = this._queue.shift();
    this._activeItem = current;

    if (current.cancelled || this._isStopped) return;

    // Await audioBuffer (already pre-fetched or fast completing)
    let buffer = current.audioBuffer;
    if (!buffer) {
      buffer = await current.promise;
    }

    if (current.cancelled || this._isStopped) return;

    // If buffer unavailable, do NOT fallback to browser voice (enforces single canonical voice identity)
    if (!buffer) {
      console.warn(`[DESKTOP_TTS_QUEUE] Chunk #${current.id} buffer unavailable — skipping to preserve single canonical voice identity`);
      return this._playNext();
    }

    // Playback with Web Audio API
    try {
      const ctx = this._getAudioContext();
      if (ctx.state === 'suspended') await ctx.resume();
      if (current.cancelled || this._isStopped) return;
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(this._analyser);

      this._currentSource = source;

      // Start amplitude monitoring & sync output RMS to voiceController for echo gating
      const dataArray = new Uint8Array(this._analyser.frequencyBinCount);
      clearInterval(this._ampInterval);
      this._ampInterval = setInterval(() => {
        if (!this._analyser || this._isStopped) return;
        this._analyser.getByteFrequencyData(dataArray);
        let sum = 0;
        for (let i = 0; i < dataArray.length; i++) sum += dataArray[i];
        const avg = sum / dataArray.length;
        const norm = Math.min(1, avg / 128);
        this._callbacks.onAmplitude?.(norm);
        this._getVoiceController()?.notifyOutputRms?.(norm);
      }, 40);

      console.log(`[DESKTOP_TTS_QUEUE] ▶ Playing chunk #${current.id} via WebAudio: "${current.text.slice(0, 40)}..."`);

      await new Promise((resolve) => {
        source.onended = () => {
          if (this._currentSource === source) this._currentSource = null;
          resolve();
        };
        source.start(0);
        // Playback of a typed reply must never turn on Live Mode.
        const voice = this._getVoiceController();
        if (voice?.isLiveMode?.()) voice.notifyTtsPlaybackState?.('PLAYING');
        this._callbacks.onSentenceStart?.(current.text, current.emotion);
      });

      // Advance immediately to next pre-buffered chunk (gapless!)
      if (!current.cancelled) this._playNext();
    } catch (playErr) {
      console.warn('[DESKTOP_TTS_QUEUE] Playback error:', playErr);
      if (!current.cancelled) this._playNext();
    }
  }

  async _speakViaBrowser(text, emotion) {
    if (typeof window === 'undefined' || !window.speechSynthesis || this._isStopped) return;

    return new Promise((resolve) => {
      try {
        window.speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(text.slice(0, 500));
        const voices = window.speechSynthesis.getVoices();

        // Strictly filter eligible female voices using isFemaleVoice validator
        const eligibleFemaleVoices = voices.filter(v => isFemaleVoice(v));

        // 1. Strictly prefer natural Indian / Hindi female voices
        const preferredVoice =
          eligibleFemaleVoices.find(v =>
            (v.lang?.startsWith('hi') || v.lang?.includes('IN')) &&
            (v.name.toLowerCase().includes('female') || v.name.toLowerCase().includes('swara') || v.name.toLowerCase().includes('heera') || v.name.toLowerCase().includes('kalpana'))
          ) ||
          eligibleFemaleVoices.find(v =>
            (v.lang?.startsWith('en-IN') || v.name.toLowerCase().includes('india')) &&
            (v.name.toLowerCase().includes('female') || v.name.toLowerCase().includes('neerja') || v.name.toLowerCase().includes('veena'))
          ) ||
          eligibleFemaleVoices.find(v =>
            v.name.toLowerCase().includes('female') ||
            v.name.toLowerCase().includes('zira') ||
            v.name.toLowerCase().includes('aria') ||
            v.name.toLowerCase().includes('jenny') ||
            v.name.toLowerCase().includes('siri') ||
            v.name.toLowerCase().includes('samantha') ||
            v.name.toLowerCase().includes('hazel')
          );

        // HARD ASSERTION: Never speak with default voice or male voice
        if (!preferredVoice) {
          console.error('[DESKTOP_TTS_QUEUE] NO_VALID_FEMALE_VOICE_AVAILABLE — Refusing to speak with male default voice');
          resolve();
          return;
        }

        console.log(`[DESKTOP_TTS_QUEUE AUDIT] Speaking via verified female voice: ${preferredVoice.name} | Gender: FEMALE`);
        u.voice = preferredVoice;
        u.rate = 1.0;
        u.pitch = 1.05;

        let ampInterval = setInterval(() => {
          if (this._isStopped) {
            clearInterval(ampInterval);
            return;
          }
          const val = 0.25 + Math.random() * 0.45;
          this._callbacks.onAmplitude?.(val);
          this._getVoiceController()?.notifyOutputRms?.(val);
        }, 50);

        u.onstart = () => {
          this._callbacks.onSentenceStart?.(text, emotion);
          this._getVoiceController()?.notifyTtsPlaybackState?.('PLAYING');
        };

        const done = () => {
          clearInterval(ampInterval);
          this._callbacks.onAmplitude?.(0);
          this._getVoiceController()?.notifyOutputRms?.(0);
          resolve();
        };

        u.onend = done;
        u.onerror = done;

        window.speechSynthesis.speak(u);
      } catch (err) {
        console.warn('[DESKTOP_TTS_QUEUE] Local speech synthesis error:', err);
        resolve();
      }
    });
  }

  _finishSession() {
    this._activeItem = null;
    this._isPlaying = false;
    clearInterval(this._ampInterval);
    this._callbacks.onAmplitude?.(0);
    this._getVoiceController()?.notifyOutputRms?.(0);
    this._getVoiceController()?.notifyTtsPlaybackState?.('ENDING');
    this._callbacks.onEnd?.();
    console.log('[DESKTOP_TTS_QUEUE] All queued audio finished playback.');
  }

  stop() {
    this._isStopped = true;
    this._isPlaying = false;
    this._isStreamDone = false;

    // Abort all pre-fetching requests
    // The clip currently decoding or playing has already left the queue.
    if (this._activeItem) {
      this._activeItem.cancelled = true;
      this._activeItem.abortCtrl.abort();
      this._activeItem = null;
    }
    for (const item of this._queue) {
      item.cancelled = true;
      try {
        item.abortCtrl?.abort();
      } catch (_) {}
    }
    this._queue = [];

    // Stop current source
    if (this._currentSource) {
      try {
        this._currentSource.stop();
        this._currentSource.disconnect();
      } catch (_) {}
      this._currentSource = null;
    }

    if (typeof window !== 'undefined' && window.speechSynthesis) {
      try { window.speechSynthesis.cancel(); } catch (_) {}
    }

    clearInterval(this._ampInterval);
    this._ampInterval = null;

    this._getVoiceController()?.notifyOutputRms?.(0);
    this._getVoiceController()?.notifyTtsPlaybackState?.('IDLE');

    this._callbacks.onAmplitude?.(0);
    if (typeof window !== 'undefined') {
      window.__novaMouth = 0;
    }
    console.log('[DESKTOP_TTS_QUEUE] Queue stopped and cleared (instant abort).');
  }

  isSpeaking() {
    return this._isPlaying;
  }
}

// Global Singleton for Desktop
export const desktopTtsQueue = new DesktopTTSQueue();
export default desktopTtsQueue;

