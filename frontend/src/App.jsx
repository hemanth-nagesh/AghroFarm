import React, { useEffect, useRef, useState } from "react";
import { BrandLogoIcon, HeaderFarmScene } from "./components/AgriIcons.jsx";
import Chat from "./components/Chat.jsx";
import LocationPicker from "./components/LocationPicker.jsx";
import PhotoInput from "./components/PhotoInput.jsx";
import Recorder from "./components/Recorder.jsx";
import { getTimeOfDay, t } from "./utils/i18n.js";
import { StreamingMp3Player, consumeSseStream } from "./utils/streamingAudio.js";

const LANG_KEY = "kisan_voice_lang";
const SPEECH_LANG = { te: "te-IN", kn: "kn-IN" };

function getStoredLang() {
  try {
    return localStorage.getItem(LANG_KEY) === "kn" ? "kn" : "te";
  } catch {
    return "te";
  }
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
  const [lang, setLang] = useState(getStoredLang);
  const [textMode, setTextMode] = useState(false);
  const [draft, setDraft] = useState("");
  const [playingId, setPlayingId] = useState(null);

  const langRef = useRef(lang);
  const mainRef = useRef(null);
  const photoInputRef = useRef(null);
  const objectUrlsRef = useRef(new Set());
  const audioRef = useRef(null);
  const mp3PlayerRef = useRef(null);
  const streamAbortRef = useRef(null);
  const msgIdRef = useRef(0);
  const timeOfDay = getTimeOfDay();

  const nextMsgId = () => {
    msgIdRef.current += 1;
    return `msg-${msgIdRef.current}`;
  };

  useEffect(() => {
    langRef.current = lang;
    try {
      localStorage.setItem(LANG_KEY, lang);
    } catch {
      // storage unavailable (private mode)
    }
    if (typeof document !== "undefined") {
      document.documentElement.lang = lang;
      document.title = t(lang, "page_title");
    }
  }, [lang]);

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
    const speechLang = SPEECH_LANG[langRef.current] || "te-IN";
    utterance.lang = speechLang;
    const voices = window.speechSynthesis.getVoices?.() || [];
    const prefix = speechLang.slice(0, 2);
    const localVoice = voices.find((v) => v.lang?.toLowerCase().startsWith(prefix));
    if (localVoice) utterance.voice = localVoice;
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

    // Restore recent turns so a page reload doesn't wipe the conversation.
    fetch(`/api/history/${sessionId}?limit=20`)
      .then((r) => (r.ok ? r.json() : { turns: [] }))
      .then((data) => {
        const turns = Array.isArray(data?.turns) ? data.turns : [];
        if (turns.length === 0) return;
        const restored = turns.flatMap((turn) => [
          { id: nextMsgId(), role: "user", text: turn.transcript || "" },
          {
            id: nextMsgId(),
            role: "assistant",
            text: turn.answer || "",
            streaming: false,
            audioUrl: null,
            sources: [],
            agents: [],
            cards: null,
          },
        ]);
        setMessages((prev) => (prev.length > 0 ? prev : restored));
      })
      .catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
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

  const openCamera = () => {
    if (loading || recording) return;
    photoInputRef.current?.click();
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

  const sendQuestion = async ({ audioBlob = null, text = "" } = {}) => {
    if (loading) return;
    const typed = (text || "").trim();
    if (!audioBlob && !photo && !typed) return;

    const activeLang = langRef.current;
    const hasPhoto = Boolean(photo);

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

    mp3Player.unlock();
    mp3Player.reset({
      onPlayStart: () => setPlayingId(assistantMsgId),
      onComplete: () => setPlayingId((curr) => (curr === assistantMsgId ? null : curr)),
    });

    const userLabel = typed
      ? typed
      : audioBlob
        ? hasPhoto
          ? t(activeLang, "label_voice_photo")
          : t(activeLang, "label_voice")
        : t(activeLang, "label_photo");

    const initialStage = audioBlob
      ? "transcribing"
      : hasPhoto
        ? "analyzing_photo"
        : "thinking";

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", text: userLabel, photoUrl: photoPreview || null },
      {
        id: assistantMsgId,
        role: "assistant",
        text: "",
        streaming: true,
        statusStage: initialStage,
        statusText: t(activeLang, `stage_${initialStage}`),
        audioUrl: null,
        sources: [],
        agents: [],
        cards: null,
      },
    ]);

    const form = new FormData();
    form.append("session_id", sessionId);
    form.append("lang", activeLang);
    if (typed) form.append("text", typed);
    if (audioBlob) form.append("audio", audioBlob, "q.wav");
    if (photo) form.append("photo", photo, "crop.jpg");
    if (profile?.village) form.append("village", profile.village);
    if (profile?.district) form.append("district", profile.district);
    if (profile?.lat != null) form.append("lat", String(profile.lat));
    if (profile?.lon != null) form.append("lon", String(profile.lon));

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
        let errDetail = t(activeLang, "server_error");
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
            const stage =
              event.stage === "transcribing"
                ? "transcribing"
                : hasPhoto
                  ? "analyzing_photo"
                  : "thinking";
            updateAssistant((m) => ({
              ...m,
              statusStage: stage,
              statusText: t(activeLang, `stage_${stage}`),
            }));
            break;
          }
          case "answer": {
            finalAnswer = event.answer || "";
            vibrate(15);
            updateAssistant((m) => ({
              ...m,
              text: finalAnswer || t(activeLang, "no_answer"),
              streaming: false,
              statusStage: "",
              statusText: "",
              sources: Array.isArray(event.sources) ? event.sources : m.sources || [],
              agents: Array.isArray(event.agents) ? event.agents : m.agents || [],
              cards: event.cards && typeof event.cards === "object" ? event.cards : m.cards || null,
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
              text: finalAnswer || m.text || t(activeLang, "no_answer"),
              streaming: false,
              statusStage: "",
              statusText: "",
              audioUrl: replayUrl,
              sources:
                Array.isArray(event.sources) && event.sources.length > 0
                  ? event.sources
                  : m.sources || [],
              agents:
                Array.isArray(event.agents) && event.agents.length > 0
                  ? event.agents
                  : m.agents || [],
              cards: event.cards && typeof event.cards === "object" ? event.cards : m.cards || null,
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
        updateAssistant((m) => ({ ...m, streaming: false, statusStage: "", statusText: "" }));
        return;
      }
      const errText = err.message || t(activeLang, "network_error");
      updateAssistant((m) => ({
        ...m,
        text: m.text || errText,
        streaming: false,
        statusStage: "",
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

  const submitDraft = (e) => {
    e.preventDefault();
    const q = draft.trim();
    if (loading || (!q && !photo)) return;
    setDraft("");
    sendQuestion({ text: q });
  };

  const pickPrompt = (q) => {
    if (loading) return;
    sendQuestion({ text: q });
  };

  return (
    <div className="app-shell">
      <div className="app-top">
        <header className={`app-header tod-${timeOfDay}`}>
          <HeaderFarmScene />
          <div className="header-brand">
            <BrandLogoIcon size={36} />
            <div className="header-title">
              <h1>{t(lang, "app_title")}</h1>
              <p className="subtitle">{t(lang, "app_subtitle")}</p>
            </div>
          </div>
          <div className="header-actions">
            <div className="lang-switch" role="group" aria-label="భాష / ಭಾಷೆ">
              {[
                ["te", "తెలుగు"],
                ["kn", "ಕನ್ನಡ"],
              ].map(([code, label]) => (
                <button
                  key={code}
                  type="button"
                  className={`lang-btn ${lang === code ? "active" : ""}`}
                  aria-pressed={lang === code}
                  onClick={() => setLang(code)}
                  disabled={loading || recording}
                >
                  {label}
                </button>
              ))}
            </div>
            {health && (
              <span className={`health-pill ${health.database_connected ? "ok" : "warn"}`}>
                <span className="health-dot" aria-hidden="true" />
                {health.database_connected ? t(lang, "db_ready") : t(lang, "db_offline")}
              </span>
            )}
          </div>
        </header>

        <LocationPicker profile={profile} lang={lang} onSave={saveProfile} />
      </div>

      <main className="app-main" ref={mainRef}>
        <Chat
          messages={messages}
          loading={loading}
          playingId={playingId}
          lang={lang}
          onPickPrompt={pickPrompt}
          onOpenCamera={openCamera}
          onToggleSpeak={(msg) => playMessage(msg, { toggle: true })}
        />
      </main>

      <footer className="bottom-dock">
        {recordError && <p className="dock-error">{recordError}</p>}

        {photo && photoPreview && (
          <div className="dock-photo-strip">
            <div className="photo-preview">
              <img src={photoPreview} alt={t(lang, "photo_alt")} />
              <button
                type="button"
                className="btn-clear"
                onClick={clearPhoto}
                aria-label={t(lang, "photo_remove")}
              >
                ×
              </button>
            </div>
            <span className="dock-photo-hint">{t(lang, "photo_hint")}</span>
          </div>
        )}

        {textMode && (
          <form className="text-row" onSubmit={submitDraft}>
            <input
              type="text"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={t(lang, "text_placeholder")}
              maxLength={1000}
              enterKeyHint="send"
              autoComplete="off"
              aria-label={t(lang, "kbd_open")}
              disabled={loading || recording}
            />
            <button
              type="submit"
              className="btn-primary btn-send-text"
              disabled={loading || recording || (!draft.trim() && !photo)}
            >
              {t(lang, "send")}
            </button>
          </form>
        )}

        <div className="dock-controls">
          <div className="dock-side dock-left">
            <PhotoInput
              inputRef={photoInputRef}
              lang={lang}
              disabled={loading || recording}
              hasPhoto={Boolean(photo)}
              onSelect={handlePhotoSelect}
              onError={setRecordError}
            />
          </div>

          <div className="dock-center">
            <Recorder
              lang={lang}
              disabled={loading}
              onRecordingChange={handleRecordingChange}
              onError={setRecordError}
              onRecorded={(blob) => sendQuestion({ audioBlob: blob })}
            />
          </div>

          <div className="dock-side dock-right">
            <button
              type="button"
              className={`btn-icon btn-kbd ${textMode ? "active" : ""}`}
              onClick={() => setTextMode((v) => !v)}
              disabled={recording}
              aria-label={textMode ? t(lang, "kbd_close") : t(lang, "kbd_open")}
              aria-pressed={textMode}
              title={t(lang, "kbd_open")}
            >
              <svg viewBox="0 0 24 24" width="23" height="23" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <rect x="2" y="6" width="20" height="12" rx="2" />
                <path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10" />
              </svg>
            </button>
            {photo && !recording && (
              <button
                type="button"
                className="btn-icon btn-send-photo"
                onClick={() => sendQuestion()}
                disabled={loading}
                aria-label={t(lang, "photo_send")}
                title={t(lang, "photo_send")}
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
