/**
 * Progressive MP3 streaming player (MediaSource Extensions with Blob fallback) + SSE stream parser.
 */

function base64ToUint8Array(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
}

// Tiny 44-byte valid silent WAV data URI used to unlock HTMLAudioElement inside a mobile user gesture
const SILENT_WAV_DATA_URI =
  "data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA";

/**
 * Progressive MP3 SSE streaming player using MediaSource Extensions (MSE) when available,
 * with automatic buffered Blob fallback and mobile autoplay unlocking.
 * Stores chunks for instant zero-latency replay.
 */
export class StreamingMp3Player {
  constructor({ onPlayStart, onComplete } = {}) {
    this.audio = typeof Audio !== "undefined" ? new Audio() : null;
    if (this.audio) {
      this.audio.preload = "auto";
      this.audio.playsInline = true;
      this.audio.setAttribute("playsinline", "");
    }
    this.onPlayStart = onPlayStart || (() => {});
    this.onComplete = onComplete || (() => {});
    this.mediaSource = null;
    this.sourceBuffer = null;
    this.objectUrl = null;
    this.pendingQueue = [];
    this.rawChunks = [];
    this.streamEnded = false;
    this.stopped = false;
    this.useMse = false;
    this.playStarted = false;
    this._endOfStreamDone = false;
    this._mseFailed = false;
    this._unlocked = false;
  }

  /**
   * Call synchronously inside a user gesture (e.g. mic button tap or send click)
   * so iOS Safari / Android Chrome allow async playback after STT/LLM/auto-stop.
   */
  unlock() {
    if (!this.audio || this._unlocked) return;
    try {
      this.audio.muted = true;
      this.audio.src = SILENT_WAV_DATA_URI;
      const p = this.audio.play();
      if (p && typeof p.then === "function") {
        p.then(() => {
          this._unlocked = true;
          this.audio.pause();
          this.audio.currentTime = 0;
          this.audio.muted = false;
        }).catch(() => {
          this.audio.muted = false;
        });
      } else {
        this._unlocked = true;
        this.audio.pause();
        this.audio.muted = false;
      }
    } catch {
      this.audio.muted = false;
    }
  }

  static supportsMseMp3() {
    if (typeof window === "undefined") return false;
    // Standard MediaSource only (iOS ManagedMediaSource stalls/fails on raw audio/mpeg frames)
    const MS = window.MediaSource;
    if (!MS || typeof MS.isTypeSupported !== "function") return false;
    try {
      return MS.isTypeSupported("audio/mpeg");
    } catch {
      return false;
    }
  }

  reset({ onPlayStart, onComplete } = {}) {
    this.stop();
    if (onPlayStart) this.onPlayStart = onPlayStart;
    if (onComplete) this.onComplete = onComplete;
    this.pendingQueue = [];
    this.rawChunks = [];
    this.streamEnded = false;
    this.stopped = false;
    this.playStarted = false;
    this._endOfStreamDone = false;
    this._mseFailed = false;
    this.useMse = false;

    if (!this.audio) return;
    this.audio.muted = false;
    this.audio.onended = () => {
      if (!this.stopped) this.onComplete();
    };
    this.audio.onerror = () => {
      if (this.stopped) return;
      if (this.useMse) {
        this._mseFailed = true;
        this.useMse = false;
        this.playStarted = false;
        if (this.streamEnded) {
          this._playFromBlob();
        }
        return;
      }
      this.onComplete();
    };

    if (StreamingMp3Player.supportsMseMp3()) {
      const MS = window.MediaSource;
      try {
        this.mediaSource = new MS();
        this.objectUrl = URL.createObjectURL(this.mediaSource);
        this.audio.src = this.objectUrl;
        this.useMse = true;

        this.mediaSource.addEventListener("sourceopen", () => {
          if (this.stopped || !this.mediaSource) return;
          try {
            const sb = this.mediaSource.addSourceBuffer("audio/mpeg");
            this.sourceBuffer = sb;
            sb.addEventListener("updateend", () => this._flushQueue());
            sb.addEventListener("error", () => {
              this._mseFailed = true;
              this.useMse = false;
              this.playStarted = false;
              if (this.streamEnded) this._playFromBlob();
            });
            this._flushQueue();
          } catch {
            this._mseFailed = true;
            this.useMse = false;
            this.playStarted = false;
            if (this.streamEnded) this._playFromBlob();
          }
        }, { once: true });
      } catch {
        this.useMse = false;
        this.mediaSource = null;
      }
    }
  }

  _tryStartPlayback() {
    if (this.stopped || this.playStarted || !this.audio) return;
    this.playStarted = true;
    this.onPlayStart();
    const p = this.audio.play();
    if (p && typeof p.catch === "function") {
      p.catch(() => {
        // Ignore autoplay block; user can tap speaker to replay from blob
        if (!this.stopped) this.onComplete();
      });
    }
  }

  _playFromBlob() {
    const blob = this.buildReplayBlob();
    if (blob && this.audio) {
      if (this.objectUrl) {
        URL.revokeObjectURL(this.objectUrl);
      }
      this.objectUrl = URL.createObjectURL(blob);
      this.audio.src = this.objectUrl;
      this.audio.onended = () => {
        if (!this.stopped) this.onComplete();
      };
      this.playStarted = false;
      this._tryStartPlayback();
    } else {
      this.onComplete();
    }
  }

  _flushQueue() {
    if (this.stopped || !this.useMse || !this.sourceBuffer || this.sourceBuffer.updating) return;
    if (this.pendingQueue.length > 0) {
      const next = this.pendingQueue.shift();
      try {
        this.sourceBuffer.appendBuffer(next);
        this._tryStartPlayback();
      } catch {
        this._mseFailed = true;
        this.useMse = false;
        this.playStarted = false;
        if (this.streamEnded) this._playFromBlob();
      }
      return;
    }
    if (
      this.streamEnded &&
      !this._endOfStreamDone &&
      this.mediaSource &&
      this.mediaSource.readyState === "open"
    ) {
      this._endOfStreamDone = true;
      try {
        this.mediaSource.endOfStream();
      } catch {
        // already closed
      }
    }
  }

  enqueueBase64(b64) {
    if (this.stopped || !b64) return false;
    const bytes = base64ToUint8Array(b64);
    if (!bytes.byteLength) return false;
    this.rawChunks.push(bytes);

    if (this.useMse && !this._mseFailed) {
      this.pendingQueue.push(bytes);
      this._flushQueue();
    }
    return true;
  }

  buildReplayBlob() {
    if (!this.rawChunks.length) return null;
    return new Blob(this.rawChunks, { type: "audio/mpeg" });
  }

  markStreamEnded() {
    this.streamEnded = true;
    if (this.stopped) return;
    if (!this.rawChunks.length) {
      this.onComplete();
      return;
    }
    if (this.useMse && !this._mseFailed) {
      this._flushQueue();
      if (!this.playStarted) this._tryStartPlayback();
      return;
    }
    // Fallback for browsers without MSE audio/mpeg (e.g. iOS Safari): play full blob right away
    this._playFromBlob();
  }

  stop() {
    this.stopped = true;
    this.pendingQueue = [];
    if (this.audio) {
      this.audio.onended = null;
      this.audio.onerror = null;
      try {
        // Pause without removeAttribute("src")/load() so mobile Safari keeps gesture unlock intact
        this.audio.pause();
        this.audio.currentTime = 0;
      } catch {
        // ignore
      }
    }
    if (this.objectUrl) {
      URL.revokeObjectURL(this.objectUrl);
      this.objectUrl = null;
    }
    this.sourceBuffer = null;
    this.mediaSource = null;
    this.useMse = false;
  }

  dispose() {
    this.stop();
    this.audio = null;
  }
}

/**
 * Parse SSE `data: {...}` events from a chunked Fetch ReadableStream.
 */
export async function consumeSseStream(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const processBuffer = (flush = false) => {
    const parts = buffer.split(/\r?\n\r?\n/);
    if (!flush) {
      buffer = parts.pop() || "";
    } else {
      buffer = "";
    }
    for (const block of parts) {
      const lines = block.split(/\r?\n/);
      const dataLines = [];
      for (const line of lines) {
        if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trimStart());
        }
      }
      if (!dataLines.length) continue;
      const raw = dataLines.join("\n").trim();
      if (!raw || raw === "[DONE]") continue;
      try {
        const parsed = JSON.parse(raw);
        onEvent(parsed);
      } catch {
        // Ignore malformed partial frame
      }
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    processBuffer(false);
  }
  buffer += decoder.decode();
  processBuffer(true);
}
