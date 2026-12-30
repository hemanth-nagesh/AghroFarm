import React, { useEffect, useRef, useState } from "react";
import { t } from "../utils/i18n.js";
import { encodeWavFromFloat32 } from "../utils/wavEncoder.js";

const MAX_SECONDS = 30;
const SILENCE_STOP_MS = 2000;
const MIN_SPEECH_RMS = 0.015;
const MIN_SPEECH_MS = 250;
const NOISE_ADAPT_ALPHA = 0.08;
const SPEECH_SNR_MULTIPLIER = 2.6;
const MAX_NOISE_FLOOR = 0.04;
const LEAD_PAD_MS = 350; // keep a little audio before the first word
const TAIL_PAD_MS = 450; // ...and after the last word
const METER_INTERVAL_MS = 62; // ~16 fps keeps low-end Android smooth
const RING_RADIUS = 37;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

// Runs on the audio rendering thread; batches 128-sample quanta into 4096-sample frames.
const WORKLET_SRC = `
class CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(4096);
    this.len = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) {
      let i = 0;
      while (i < ch.length) {
        const n = Math.min(ch.length - i, this.buf.length - this.len);
        this.buf.set(ch.subarray(i, i + n), this.len);
        this.len += n;
        i += n;
        if (this.len === this.buf.length) {
          const out = this.buf.slice(0);
          this.port.postMessage(out, [out.buffer]);
          this.len = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor("kisan-capture", CaptureProcessor);
`;

function computeRms(samples) {
  let sum = 0;
  for (let i = 0; i < samples.length; i++) {
    sum += samples[i] * samples[i];
  }
  return samples.length > 0 ? Math.sqrt(sum / samples.length) : 0;
}

function vibrate(pattern) {
  try {
    if (typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
      navigator.vibrate(pattern);
    }
  } catch {
    // ignore unsupported vibration API
  }
}

export default function Recorder({ lang = "te", onRecorded, onRecordingChange, onError, disabled }) {
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [voiceLevel, setVoiceLevel] = useState(0);
  const [silenceProgress, setSilenceProgress] = useState(0);

  const audioCtxRef = useRef(null);
  const streamRef = useRef(null);
  const captureNodeRef = useRef(null);
  const sinkRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);
  const autoStopRef = useRef(null);
  const stoppingRef = useRef(false);
  const hasSpokenRef = useRef(false);
  const speechMsRef = useRef(0);
  const lastSpeechAtRef = useRef(0);
  const lastMeterAtRef = useRef(0);
  const noiseFloorRef = useRef(0.005);
  const firstLoudIdxRef = useRef(-1);
  const lastLoudIdxRef = useRef(-1);
  const frameMsRef = useRef(85);
  const onRecordedRef = useRef(onRecorded);
  const onRecordingChangeRef = useRef(onRecordingChange);
  const onErrorRef = useRef(onError);

  useEffect(() => {
    onRecordedRef.current = onRecorded;
    onRecordingChangeRef.current = onRecordingChange;
    onErrorRef.current = onError;
  }, [onRecorded, onRecordingChange, onError]);

  const cleanup = () => {
    if (timerRef.current) clearInterval(timerRef.current);
    if (autoStopRef.current) clearTimeout(autoStopRef.current);
    timerRef.current = null;
    autoStopRef.current = null;
  };

  // Drop leading/trailing silence (with a small pad) to shrink the upload and speed up STT.
  const trimSilence = (chunks) => {
    if (!hasSpokenRef.current || firstLoudIdxRef.current < 0) return chunks;
    const leadFrames = Math.ceil(LEAD_PAD_MS / frameMsRef.current);
    const tailFrames = Math.ceil(TAIL_PAD_MS / frameMsRef.current);
    const start = Math.max(0, firstLoudIdxRef.current - leadFrames);
    const end = Math.min(chunks.length, lastLoudIdxRef.current + tailFrames + 1);
    return end > start ? chunks.slice(start, end) : chunks;
  };

  const stopRecording = async ({ auto = false } = {}) => {
    if (!audioCtxRef.current || stoppingRef.current) return;
    stoppingRef.current = true;
    cleanup();
    setRecording(false);
    setVoiceLevel(0);
    setSilenceProgress(0);
    onRecordingChangeRef.current?.(false);
    if (auto) vibrate([20, 40, 20]);

    const ctx = audioCtxRef.current;
    const sampleRate = ctx.sampleRate;
    audioCtxRef.current = null;

    const node = captureNodeRef.current;
    if (node) {
      if (node.port) node.port.onmessage = null;
      if ("onaudioprocess" in node) node.onaudioprocess = null;
      node.disconnect();
      captureNodeRef.current = null;
    }
    if (sinkRef.current) {
      sinkRef.current.disconnect();
      sinkRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    await ctx.close().catch(() => {});

    const chunks = trimSilence(chunksRef.current);
    chunksRef.current = [];
    stoppingRef.current = false;
    if (chunks.length > 0) {
      const wavBlob = encodeWavFromFloat32(chunks, sampleRate, 16000);
      onRecordedRef.current?.(wavBlob);
    }
    setSeconds(0);
  };

  // Adaptive voice-activity detection shared by the AudioWorklet and ScriptProcessor paths.
  const handleFrame = (input, sampleRate) => {
    if (stoppingRef.current) return;
    const idx = chunksRef.current.length;
    chunksRef.current.push(input);

    const rms = computeRms(input);
    const frameMs = (input.length / sampleRate) * 1000;
    frameMsRef.current = frameMs;
    const threshold = Math.max(MIN_SPEECH_RMS, noiseFloorRef.current * SPEECH_SNR_MULTIPLIER);
    const now = performance.now();

    let nextSilence = 0;
    if (rms >= threshold) {
      if (firstLoudIdxRef.current < 0) firstLoudIdxRef.current = idx;
      lastLoudIdxRef.current = idx;
      speechMsRef.current += frameMs;
      if (speechMsRef.current >= MIN_SPEECH_MS) {
        hasSpokenRef.current = true;
      }
      lastSpeechAtRef.current = now;
    } else {
      const nextFloor =
        noiseFloorRef.current * (1 - NOISE_ADAPT_ALPHA) + rms * NOISE_ADAPT_ALPHA;
      noiseFloorRef.current = Math.min(MAX_NOISE_FLOOR, nextFloor);

      if (hasSpokenRef.current) {
        const silentMs = now - lastSpeechAtRef.current;
        nextSilence = Math.min(1, silentMs / SILENCE_STOP_MS);
        if (silentMs >= SILENCE_STOP_MS) {
          stopRecording({ auto: true });
          return;
        }
      }
    }

    if (now - lastMeterAtRef.current >= METER_INTERVAL_MS) {
      lastMeterAtRef.current = now;
      const norm = Math.min(1, Math.max(0, (rms - 0.004) / 0.12));
      setVoiceLevel(norm);
      setSilenceProgress(nextSilence);
    }
  };

  const createCaptureNode = async (ctx, source) => {
    if (ctx.audioWorklet && typeof AudioWorkletNode !== "undefined") {
      const url = URL.createObjectURL(new Blob([WORKLET_SRC], { type: "application/javascript" }));
      try {
        await ctx.audioWorklet.addModule(url);
        const node = new AudioWorkletNode(ctx, "kisan-capture", {
          numberOfInputs: 1,
          numberOfOutputs: 1,
          channelCount: 1,
        });
        node.port.onmessage = (e) => handleFrame(e.data, ctx.sampleRate);
        source.connect(node);
        return node;
      } catch {
        // fall through to ScriptProcessor on older WebViews
      } finally {
        URL.revokeObjectURL(url);
      }
    }
    const processor = ctx.createScriptProcessor(4096, 1, 1);
    processor.onaudioprocess = (e) => {
      handleFrame(new Float32Array(e.inputBuffer.getChannelData(0)), e.inputBuffer.sampleRate);
    };
    source.connect(processor);
    return processor;
  };

  const startRecording = async () => {
    onErrorRef.current?.("");
    if (!navigator.mediaDevices?.getUserMedia) {
      onErrorRef.current?.(t(lang, "mic_unsupported"));
      return;
    }
    let stream = null;
    let ctx = null;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
      });
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      ctx = new AudioCtx();
      if (ctx.state === "suspended") await ctx.resume().catch(() => {});
      const source = ctx.createMediaStreamSource(stream);

      chunksRef.current = [];
      stoppingRef.current = false;
      hasSpokenRef.current = false;
      speechMsRef.current = 0;
      lastSpeechAtRef.current = performance.now();
      lastMeterAtRef.current = 0;
      noiseFloorRef.current = 0.005;
      firstLoudIdxRef.current = -1;
      lastLoudIdxRef.current = -1;

      const node = await createCaptureNode(ctx, source);
      const sink = ctx.createGain();
      sink.gain.value = 0;
      node.connect(sink);
      sink.connect(ctx.destination);

      streamRef.current = stream;
      audioCtxRef.current = ctx;
      captureNodeRef.current = node;
      sinkRef.current = sink;

      vibrate(25);
      setRecording(true);
      setVoiceLevel(0);
      setSilenceProgress(0);
      onRecordingChangeRef.current?.(true);
      setSeconds(0);
      timerRef.current = setInterval(() => {
        setSeconds((s) => Math.min(MAX_SECONDS, s + 1));
      }, 1000);
      autoStopRef.current = setTimeout(() => {
        stopRecording({ auto: true });
      }, MAX_SECONDS * 1000);
    } catch {
      if (stream) stream.getTracks().forEach((t) => t.stop());
      if (ctx) ctx.close().catch(() => {});
      onErrorRef.current?.(t(lang, "mic_permission"));
    }
  };

  useEffect(() => {
    return () => {
      cleanup();
      if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
      if (audioCtxRef.current) audioCtxRef.current.close().catch(() => {});
    };
  }, []);

  const remaining = MAX_SECONDS - seconds;
  const dashOffset = RING_CIRCUMFERENCE * (1 - silenceProgress);
  const barMultipliers = [0.5, 0.85, 1.0, 0.8, 0.45];

  return (
    <div className="recorder">
      <div
        className={`mic-ring ${recording ? "recording" : ""}`}
        style={{ "--voice-level": voiceLevel.toFixed(3) }}
      >
        {recording && <span className="mic-reactive-halo" aria-hidden="true" />}
        {recording && silenceProgress > 0.04 && (
          <svg className="silence-arc" viewBox="0 0 84 84" aria-hidden="true">
            <circle className="silence-arc-track" cx="42" cy="42" r={RING_RADIUS} />
            <circle
              className="silence-arc-fill"
              cx="42"
              cy="42"
              r={RING_RADIUS}
              strokeDasharray={RING_CIRCUMFERENCE}
              strokeDashoffset={dashOffset}
            />
          </svg>
        )}
        <button
          type="button"
          className={`btn-mic ${recording ? "recording" : ""}`}
          onClick={recording ? () => stopRecording({ auto: false }) : startRecording}
          disabled={disabled}
          aria-label={recording ? t(lang, "mic_aria_stop") : t(lang, "mic_aria_start")}
          aria-pressed={recording}
        >
          {recording ? (
            <svg viewBox="0 0 24 24" width="28" height="28" fill="currentColor" aria-hidden="true">
              <rect x="6" y="6" width="12" height="12" rx="2.5" />
            </svg>
          ) : (
            <svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <rect x="9" y="2" width="6" height="12" rx="3" />
              <path d="M5 10a7 7 0 0 0 14 0" />
              <line x1="12" y1="17" x2="12" y2="21" />
              <line x1="8" y1="21" x2="16" y2="21" />
            </svg>
          )}
        </button>
      </div>

      {recording ? (
        <div className="mic-live-status">
          <div className="live-meter" aria-hidden="true">
            {barMultipliers.map((mult, idx) => (
              <span
                key={idx}
                style={{
                  transform: `scaleY(${(0.22 + voiceLevel * mult * 0.95).toFixed(2)})`,
                }}
              />
            ))}
          </div>
          <span className="mic-label recording">
            {remaining}{t(lang, "sec_suffix")}
          </span>
        </div>
      ) : (
        <span className="mic-label">
          {disabled ? t(lang, "mic_processing") : t(lang, "mic_idle")}
        </span>
      )}
    </div>
  );
}
