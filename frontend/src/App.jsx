import React, { useEffect, useRef, useState } from "react";
import Chat from "./components/Chat.jsx";
import LocationPicker from "./components/LocationPicker.jsx";
import PhotoInput from "./components/PhotoInput.jsx";
import Recorder from "./components/Recorder.jsx";
import { StreamingMp3Player, consumeSseStream } from "./utils/streamingAudio.js";

const STAGE_LABELS_TE = {
  transcribing: "మాటలను రాస్తోంది...",
  thinking: "సమాధానం సిద్ధం చేస్తోంది...",
};

function getOrCreateSessionId() {
  const key = "kisan_voice_session_id";
  let id = localStorage.getItem(key);
  if (!id) {
    id = crypto.randomUUID();
    localStorage.setItem(key, id);
  }
  return id;
}

export default function App() {
  const [sessionId] = useState(getOrCreateSessionId);
  const [profile, setProfile] = useState({});
  const [messages, setMessages] = useState([]);
  const [photo, setPhoto] = useState(null);
  const [photoPreview, setPhotoPreview] = useState("");
  const [loading, setLoading] = useState(false);
  const [health, setHealth] = useState(null);
  const [recording, setRecording] = useState(false);
  const [recordError, setRecordError] = useState("");
  const [playingId, setPlayingId] = useState(null);
  const mainRef = useRef(null);
  const objectUrlsRef = useRef(new Set());
  const audioRef = useRef(null);
  const mp3PlayerRef = useRef(null);
  const streamAbortRef = useRef(null);
  const msgIdRef = useRef(0);

  const nextMsgId = () => {
    msgIdRef.current += 1;
    return `msg-${msgIdRef.current}`;
  };

  const stopPlayback = () => {
    if (mp3PlayerRef.current) {
      mp3PlayerRef.current.stop();
    }
    const audio = audioRef.current;
    if (audio) {
      audio.onended = null;
      audio.onerror = null;
      audio.pause();
      audio.currentTime = 0;
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setPlayingId(null);
  };

  const speakWithSynthesis = (id, text) => {
    if (!text || typeof window === "undefined" || !("speechSynthesis" in window)) {
      setPlayingId(null);
      return;
    }
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "te-IN";
    const voices = window.speechSynthesis.getVoices?.() || [];
    const teVoice = voices.find((v) => v.lang?.toLowerCase().startsWith("te"));
    if (teVoice) utterance.voice = teVoice;
    utterance.onend = () => setPlayingId((curr) => (curr === id ? null : curr));
    utterance.onerror = () => setPlayingId((curr) => (curr === id ? null : curr));
    setPlayingId(id);
    window.speechSynthesis.speak(utterance);
  };

  const playMessage = (msg, { toggle = false } = {}) => {
    if (!msg) return;
    if (toggle && playingId === msg.id) {
      stopPlayback();
      return;
    }
    stopPlayback();

    if (msg.audioUrl) {
      if (!audioRef.current) {
        audioRef.current = new Audio();
      }
      const audio = audioRef.current;
      audio.src = msg.audioUrl;
      audio.onended = () => setPlayingId((curr) => (curr === msg.id ? null : curr));
      audio.onerror = () => {
        if (toggle) {
          speakWithSynthesis(msg.id, msg.text);
        } else {
          setPlayingId((curr) => (curr === msg.id ? null : curr));
        }
      };
      setPlayingId(msg.id);
      const playPromise = audio.play();
      if (playPromise && typeof playPromise.catch === "function") {
        playPromise.catch(() => {
          setPlayingId((curr) => (curr === msg.id ? null : curr));
        });
      }
      return;
    }

    speakWithSynthesis(msg.id, msg.text);
  };

  const handleRecordingChange = (isRec) => {
    if (isRec) {
      if (streamAbortRef.current) {
        streamAbortRef.current.abort();
        streamAbortRef.current = null;
      }
      stopPlayback();
      if (!audioRef.current) {
        audioRef.current = new Audio();
      }
      if (!mp3PlayerRef.current) {
        mp3PlayerRef.current = new StreamingMp3Player();
      }
      // Unlock HTMLAudioElement on the user's mic tap so mobile auto-play works after 2s auto-stop
      mp3PlayerRef.current.unlock();
    }
    setRecording(isRec);
  };

  const createTrackedObjectUrl = (blob) => {
    const url = URL.createObjectURL(blob);
    objectUrlsRef.current.add(url);
    return url;
  };

  const revokeTrackedObjectUrl = (url) => {
    if (!url) return;
    URL.revokeObjectURL(url);
    objectUrlsRef.current.delete(url);
  };

  useEffect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => {});

    fetch(`/api/profile/${sessionId}`)
      .then((r) => (r.ok ? r.json() : {}))
      .then(setProfile)
      .catch(() => {});
  }, [sessionId]);

  useEffect(() => {
    const el = mainRef.current;
    if (el) {
      el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    }
  }, [messages, loading]);

  useEffect(() => {
    const urls = objectUrlsRef.current;
    return () => {
      if (streamAbortRef.current) {
        streamAbortRef.current.abort();
        streamAbortRef.current = null;
      }
      stopPlayback();
      if (mp3PlayerRef.current) {
        mp3PlayerRef.current.dispose();
        mp3PlayerRef.current = null;
      }
      urls.forEach((url) => URL.revokeObjectURL(url));
      urls.clear();
    };
  }, []);

  const handlePhotoSelect = (file) => {
    if (photoPreview) revokeTrackedObjectUrl(photoPreview);
    setPhoto(file);
    setPhotoPreview(createTrackedObjectUrl(file));
  };

  const clearPhoto = () => {
    if (photoPreview) revokeTrackedObjectUrl(photoPreview);
    setPhoto(null);
    setPhotoPreview("");
  };

  const saveProfile = async (update) => {
    try {
      const r = await fetch(`/api/profile/${sessionId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(update),
      });
      if (r.ok) {
        const saved = await r.json();
        setProfile(saved);
      }
    } catch {
      setProfile((prev) => ({ ...prev, ...update }));
    }
  };

  const sendQuestion = async ({ audioBlob = null } = {}) => {
    if (loading) return;
    if (!audioBlob && !photo) return;

    setLoading(true);
    setRecordError("");
    stopPlayback();
    if (streamAbortRef.current) {
      streamAbortRef.current.abort();
    }
    const abortController = new AbortController();
    streamAbortRef.current = abortController;

    if (!audioRef.current) {
      audioRef.current = new Audio();
    }
    if (!mp3PlayerRef.current) {
      mp3PlayerRef.current = new StreamingMp3Player();
    }
    const mp3Player = mp3PlayerRef.current;
    const userMsgId = nextMsgId();
    const assistantMsgId = nextMsgId();

    // Unlock before reset() so unlock() never overwrites a MediaSource src URL
    mp3Player.unlock();
    mp3Player.reset({
      onPlayStart: () => setPlayingId(assistantMsgId),
      onComplete: () => setPlayingId((curr) => (curr === assistantMsgId ? null : curr)),
    });

    const userLabel = audioBlob
      ? photo
        ? "వాయిస్ + పంట ఫోటో..."
        : "వాయిస్ ప్రశ్న..."
      : "పంట ఫోటో...";

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", text: userLabel, photoUrl: photoPreview || null },
      {
        id: assistantMsgId,
        role: "assistant",
        text: "",
        streaming: true,
        statusText: audioBlob ? STAGE_LABELS_TE.transcribing : STAGE_LABELS_TE.thinking,
        audioUrl: null,
        sources: [],
      },
    ]);

    const form = new FormData();
    form.append("session_id", sessionId);
    if (audioBlob) form.append("audio", audioBlob, "q.wav");
    if (photo) form.append("photo", photo, "crop.jpg");
    if (profile?.village) form.append("village", profile.village);
    if (profile?.district) form.append("district", profile.district);
    if (profile?.lat != null) form.append("lat", String(profile.lat));
    if (profile?.lon != null) form.append("lon", String(profile.lon));

    // Detach photo without revoking immediately because the chat bubble displays it
    setPhoto(null);
    setPhotoPreview("");

    const updateAssistant = (updater) => {
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantMsgId ? updater(m) : m))
      );
    };

    try {
      const r = await fetch("/api/ask/fast", {
        method: "POST",
        body: form,
        signal: abortController.signal,
      });
      if (!r.ok || !r.body) {
        let errDetail = "సర్వర్‌లో లోపం జరిగింది.";
        try {
          const errJson = await r.json();
          if (errJson?.detail) errDetail = errJson.detail;
        } catch {
          // ignore non-json error body
        }
        throw new Error(errDetail);
      }

      let gotAudioChunk = false;
      let finalAnswer = "";

      await consumeSseStream(r, (event) => {
        switch (event.type) {
          case "transcript": {
            if (event.transcript) {
              setMessages((prev) =>
                prev.map((m) => (m.id === userMsgId ? { ...m, text: event.transcript } : m))
              );
            }
            break;
          }
          case "status": {
            const label = STAGE_LABELS_TE[event.stage] || "ఆలోచిస్తోంది...";
            updateAssistant((m) => ({ ...m, statusText: label }));
            break;
          }
          case "answer": {
            // Show clean display_te immediately while MP3 SSE streams!
            finalAnswer = event.answer || "";
            updateAssistant((m) => ({
              ...m,
              text: finalAnswer || "సమాధానం రాలేదు.",
              streaming: false,
              statusText: "",
              sources: Array.isArray(event.sources) ? event.sources : m.sources || [],
            }));
            break;
          }
          case "audio_chunk": {
            if (event.mp3_base64) {
              if (mp3Player.enqueueBase64(event.mp3_base64)) {
                gotAudioChunk = true;
              }
            }
            break;
          }
          case "done": {
            finalAnswer = event.answer || finalAnswer;
            if (event.transcript) {
              setMessages((prev) =>
                prev.map((m) => (m.id === userMsgId ? { ...m, text: event.transcript } : m))
              );
            }
            const replayBlob = gotAudioChunk ? mp3Player.buildReplayBlob() : null;
            const replayUrl = replayBlob ? createTrackedObjectUrl(replayBlob) : null;
            updateAssistant((m) => ({
              ...m,
              text: finalAnswer || m.text || "సమాధానం రాలేదు.",
              streaming: false,
              statusText: "",
              audioUrl: replayUrl,
              sources:
                Array.isArray(event.sources) && event.sources.length > 0
                  ? event.sources
                  : m.sources || [],
            }));
            break;
          }
          default:
            break;
        }
      });

      if (gotAudioChunk) {
        mp3Player.markStreamEnded();
      } else if (finalAnswer) {
        speakWithSynthesis(assistantMsgId, finalAnswer);
      }
    } catch (err) {
      if (err?.name === "AbortError") {
        updateAssistant((m) => ({ ...m, streaming: false, statusText: "" }));
        return;
      }
      const errText = err.message || "నెట్‌వర్క్ లోపం. దయచేసి మళ్లీ ప్రయత్నించండి.";
      updateAssistant((m) => ({
        ...m,
        text: m.text || errText,
        streaming: false,
        statusText: "",
      }));
      speakWithSynthesis(assistantMsgId, errText);
    } finally {
      if (streamAbortRef.current === abortController) {
        streamAbortRef.current = null;
      }
      setLoading(false);
    }
  };

  return (
    <div className="app-shell">
      <div className="app-top">
        <header className="app-header">
          <div className="header-title">
            <h1>కిసాన్ వాయిస్</h1>
            <p className="subtitle">మీ తెలుగు వ్యవసాయ సహాయకుడు</p>
          </div>
          {health && (
            <span className={`health-pill ${health.database_connected ? "ok" : "warn"}`}>
              {health.database_connected ? "DB సిద్ధం" : "ఆఫ్‌లైన్"}
            </span>
          )}
        </header>

        <LocationPicker profile={profile} onSave={saveProfile} />
      </div>

      <main className="app-main" ref={mainRef}>
        <Chat
          messages={messages}
          loading={loading}
          playingId={playingId}
          onToggleSpeak={(msg) => playMessage(msg, { toggle: true })}
        />
      </main>

      <footer className="bottom-dock">
        {recordError && <p className="dock-error">{recordError}</p>}

        {photo && photoPreview && (
          <div className="dock-photo-strip">
            <div className="photo-preview">
              <img src={photoPreview} alt="పంట ఫోటో" />
              <button
                type="button"
                className="btn-clear"
                onClick={clearPhoto}
                aria-label="ఫోటో తొలగించు"
              >
                ×
              </button>
            </div>
            <span className="dock-photo-hint">మాట్లాడండి లేదా ఫోటోను పంపండి</span>
          </div>
        )}

        <div className="dock-controls">
          <div className="dock-side dock-left">
            <PhotoInput
              disabled={loading || recording}
              hasPhoto={Boolean(photo)}
              onSelect={handlePhotoSelect}
              onError={setRecordError}
            />
          </div>

          <div className="dock-center">
            <Recorder
              disabled={loading}
              onRecordingChange={handleRecordingChange}
              onError={setRecordError}
              onRecorded={(blob) => sendQuestion({ audioBlob: blob })}
            />
          </div>

          <div className="dock-side dock-right">
            {photo && !recording && (
              <button
                type="button"
                className="btn-icon btn-send-photo"
                onClick={() => sendQuestion()}
                disabled={loading}
                aria-label="ఫోటో పంపండి"
                title="ఫోటో పంపండి"
              >
                <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M22 2L11 13" />
                  <path d="M22 2l-7 20-4-9-9-4 20-7z" />
                </svg>
              </button>
            )}
          </div>
        </div>
      </footer>
    </div>
  );
}
