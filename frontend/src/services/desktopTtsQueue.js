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

const BACKEND = 'http://127.0.0.1:8000';

function cleanTextForTTS(text) {
  if (!text) return '';
  return text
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
    .replace(/\s{2,}/g, ' ')
    .trim();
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
    this._getAudioContext();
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
    try {
      const res = await fetch(`${BACKEND}/api/tts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text: item.text,
          voice: this.options.voice || 'nova',
          model: this.options.model || 'tts-1',
          speed: this.options.speed || 1.0,
        }),
        signal: item.abortCtrl.signal,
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
      console.log(`[DESKTOP_TTS_QUEUE] Pre-buffered chunk #${item.id} (${decodedBuffer.duration.toFixed(2)}s)`);
      return decodedBuffer;
    } catch (err) {
      if (err.name === 'AbortError' || item.cancelled) {
        return null;
      }
      console.warn(`[DESKTOP_TTS_QUEUE] Failed to pre-buffer chunk #${item.id}:`, err.message);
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

    if (current.cancelled || this._isStopped) {
      return this._playNext();
    }

    // Await audioBuffer (already pre-fetched or fast completing)
    let buffer = current.audioBuffer;
    if (!buffer) {
      buffer = await current.promise;
    }

    if (!buffer || current.cancelled || this._isStopped) {
      // Failed or cancelled chunk, move to next
      return this._playNext();
    }

    // Playback with Web Audio API
    try {
      const ctx = this._getAudioContext();
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(this._analyser);

      this._currentSource = source;

      // Start amplitude monitoring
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
      }, 40);

      this._callbacks.onSentenceStart?.(current.text, current.emotion);
      console.log(`[DESKTOP_TTS_QUEUE] ▶ Playing chunk #${current.id}: "${current.text.slice(0, 40)}..."`);

      await new Promise((resolve) => {
        source.onended = () => {
          this._currentSource = null;
          resolve();
        };
        source.start(0);
      });

      // Advance immediately to next pre-buffered chunk (gapless!)
      this._playNext();
    } catch (playErr) {
      console.warn('[DESKTOP_TTS_QUEUE] Playback error:', playErr);
      this._playNext();
    }
  }

  _finishSession() {
    this._isPlaying = false;
    clearInterval(this._ampInterval);
    this._callbacks.onAmplitude?.(0);
    this._callbacks.onEnd?.();
    console.log('[DESKTOP_TTS_QUEUE] All queued audio finished playback.');
  }

  stop() {
    this._isStopped = true;
    this._isPlaying = false;
    this._isStreamDone = false;

    // Abort all pre-fetching requests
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

    clearInterval(this._ampInterval);
    this._ampInterval = null;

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
