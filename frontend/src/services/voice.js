/**
 * JARVIS Voice Service — Pluggable TTS/STT
 * ─────────────────────────────────────────
 * Currently uses the browser's Web Speech API.
 * Future providers: ElevenLabs, OpenAI TTS, macOS `say` command.
 *
 * To add a new TTS provider:
 *   1. Create a class below implementing { speak(text): Promise<void>, stop(): void }
 *   2. Register it in PROVIDERS
 *   3. Update jarvis.config.json voice.tts.provider
 */

// ── Browser TTS (default) ─────────────────────────────────────────

class BrowserTTS {
  constructor(config = {}) {
    this.voiceName = config.voice_name || 'Samantha';
    this.rate = config.rate || 1.0;
    this.pitch = config.pitch || 1.0;
    this._onStart = null;
    this._onEnd = null;
  }

  onStart(fn) { this._onStart = fn; return this; }
  onEnd(fn)   { this._onEnd = fn;   return this; }

  speak(text) {
    return new Promise((resolve) => {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      const voices = window.speechSynthesis.getVoices();
      const voice = voices.find(v =>
        v.name === this.voiceName ||
        v.name.includes('Samantha') ||
        v.name.includes('Google UK English Female') ||
        v.lang === 'en-GB'
      );
      if (voice) u.voice = voice;
      u.rate  = this.rate;
      u.pitch = this.pitch;
      u.onstart = () => this._onStart?.();
      u.onend   = () => { this._onEnd?.(); resolve(); };
      u.onerror  = () => { this._onEnd?.(); resolve(); };
      window.speechSynthesis.speak(u);
    });
  }

  stop() {
    window.speechSynthesis.cancel();
  }
}

// ── ElevenLabs TTS (future) ────────────────────────────────────────

class ElevenLabsTTS {
  constructor(config = {}) {
    this.apiKey  = config.api_key || '';
    this.voiceId = config.voice_id || '21m00Tcm4TlvDq8ikWAM'; // Rachel
    this._onStart = null;
    this._onEnd = null;
  }

  onStart(fn) { this._onStart = fn; return this; }
  onEnd(fn)   { this._onEnd = fn;   return this; }

  // eslint-disable-next-line no-unused-vars -- stub: text will be used when ElevenLabs is implemented
  async speak(text) {
    if (!this.apiKey) {
      console.warn('ElevenLabs: API key not set');
      return;
    }
    // TODO: implement ElevenLabs streaming TTS
    console.warn('ElevenLabs TTS: coming soon');
  }

  stop() { /* TODO */ }
}

// ── Browser STT ────────────────────────────────────────────────────

export class BrowserSTT {
  constructor(config = {}) {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      this.supported = false;
      return;
    }
    this.supported = true;
    this._rec = new SpeechRec();
    this._rec.continuous = config.continuous || false;
    this._rec.interimResults = true;
    this._rec.lang = config.language || 'en-US';
  }

  onResult(fn)  { if (this._rec) this._rec.onresult = fn;  }
  onEnd(fn)     { if (this._rec) this._rec.onend    = fn;  }
  onError(fn)   { if (this._rec) this._rec.onerror  = fn;  }

  start() { this._rec?.start(); }
  stop()  { this._rec?.stop(); }
}

// ── Provider Registry ──────────────────────────────────────────────

const TTS_PROVIDERS = {
  browser:     BrowserTTS,
  elevenlabs:  ElevenLabsTTS,
  // openai:   OpenAITTS,   ← add when ready
  // macos_say: MacOSTTS,   ← add when ready
};

// ── Singleton TTS instance ─────────────────────────────────────────
// Config is read from jarvis.config.json at runtime via the backend
// For now, defaults to browser TTS.

let _tts = null;

export function getTTS(config = {}) {
  if (!_tts) {
    const providerName = config.provider || 'browser';
    const ProviderClass = TTS_PROVIDERS[providerName] || BrowserTTS;
    _tts = new ProviderClass(config);
  }
  return _tts;
}
