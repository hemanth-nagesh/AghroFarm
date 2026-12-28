import React, { useEffect, useRef, useState } from "react";
import { encodeWavFromFloat32 } from "../utils/wavEncoder.js";

const MAX_SECONDS = 30;
const SILENCE_STOP_MS = 2000;
const MIN_SPEECH_RMS = 0.015;
const MIN_SPEECH_MS = 250;
const NOISE_ADAPT_ALPHA = 0.08;
const SPEECH_SNR_MULTIPLIER = 2.6;
const MAX_NOISE_FLOOR = 0.04;

function computeRms(samples) {
  let sum = 0;
  for (let i = 0; i < samples.length; i++) {
    sum += samples[i] * samples[i];
  }
  return samples.length > 0 ? Math.sqrt(sum / samples.length) : 0;
}

export default function Recorder({ onRecorded, onRecordingChange, onError, disabled }) {
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);

  const audioCtxRef = useRef(null);
  const streamRef = useRef(null);
  const processorRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);
  const autoStopRef = useRef(null);
  const stoppingRef = useRef(false);
  const hasSpokenRef = useRef(false);
  const speechMsRef = useRef(0);
  const lastSpeechAtRef = useRef(0);
  const noiseFloorRef = useRef(0.005);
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

  const stopRecording = async () => {
    if (!audioCtxRef.current || stoppingRef.current) return;
    stoppingRef.current = true;
    cleanup();
    setRecording(false);
    onRecordingChangeRef.current?.(false);

    const ctx = audioCtxRef.current;
    const sampleRate = ctx.sampleRate;
    audioCtxRef.current = null;

    if (processorRef.current) {
      processorRef.current.onaudioprocess = null;
      processorRef.current.disconnect();
      processorRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    await ctx.close().catch(() => {});

    const chunks = chunksRef.current;
    chunksRef.current = [];
    stoppingRef.current = false;
    if (chunks.length > 0) {
      const wavBlob = encodeWavFromFloat32(chunks, sampleRate, 16000);
      onRecordedRef.current?.(wavBlob);
    }
    setSeconds(0);
  };

  const startRecording = async () => {
    onErrorRef.current?.("");
    if (!navigator.mediaDevices?.getUserMedia) {
      onErrorRef.current?.("ఈ బ్రౌజర్‌లో మైక్రోఫోన్ సపోర్ట్ లేదు.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      const source = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(4096, 1, 1);

      chunksRef.current = [];
      stoppingRef.current = false;
      hasSpokenRef.current = false;
      speechMsRef.current = 0;
      lastSpeechAtRef.current = performance.now();
      noiseFloorRef.current = 0.005;

      processor.onaudioprocess = (e) => {
        if (stoppingRef.current) return;
        const input = e.inputBuffer.getChannelData(0);
        chunksRef.current.push(new Float32Array(input));

        // Adaptive voice activity detection (VAD) for 2-second pause auto-stop
        const rms = computeRms(input);
        const frameMs = (input.length / e.inputBuffer.sampleRate) * 1000;
        const threshold = Math.max(MIN_SPEECH_RMS, noiseFloorRef.current * SPEECH_SNR_MULTIPLIER);
        const now = performance.now();

        if (rms >= threshold) {
          speechMsRef.current += frameMs;
          if (speechMsRef.current >= MIN_SPEECH_MS) {
            hasSpokenRef.current = true;
          }
          lastSpeechAtRef.current = now;
        } else {
          // Track ambient noise floor gently only during quiet frames
          const nextFloor =
            noiseFloorRef.current * (1 - NOISE_ADAPT_ALPHA) + rms * NOISE_ADAPT_ALPHA;
          noiseFloorRef.current = Math.min(MAX_NOISE_FLOOR, nextFloor);

          if (hasSpokenRef.current && now - lastSpeechAtRef.current >= SILENCE_STOP_MS) {
            stopRecording();
          }
        }
      };

      source.connect(processor);
      processor.connect(ctx.destination);

      streamRef.current = stream;
      audioCtxRef.current = ctx;
      processorRef.current = processor;

      setRecording(true);
      onRecordingChangeRef.current?.(true);
      setSeconds(0);
      timerRef.current = setInterval(() => {
        setSeconds((s) => Math.min(MAX_SECONDS, s + 1));
      }, 1000);
      autoStopRef.current = setTimeout(() => {
        stopRecording();
      }, MAX_SECONDS * 1000);
    } catch {
      onErrorRef.current?.("మైక్రోఫోన్ అనుమతి ఇవ్వండి (HTTPS అవసరం).");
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

  return (
    <div className="recorder">
      <div className={`mic-ring ${recording ? "recording" : ""}`}>
        <button
          type="button"
          className={`btn-mic ${recording ? "recording" : ""}`}
          onClick={recording ? stopRecording : startRecording}
          disabled={disabled}
          aria-label={recording ? "రికార్డింగ్ ఆపండి" : "మాట్లాడండి (తెలుగు)"}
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
      <span className={`mic-label ${recording ? "recording" : ""}`}>
        {recording
          ? `వింటోంది... ${remaining}సె`
          : disabled
            ? "ప్రాసెస్ అవుతోంది..."
            : "మాట్లాడండి"}
      </span>
    </div>
  );
}
