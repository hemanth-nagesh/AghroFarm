import React from "react";

function safeHttpUrl(raw) {
  if (!raw || typeof raw !== "string") return null;
  try {
    const parsed = new URL(raw.trim());
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
}

function sourceChipLabel(src, href) {
  try {
    const host = new URL(href).hostname.replace(/^www\./i, "");
    return host || src.title || "source";
  } catch {
    return src.title || "source";
  }
}

function uniqueValidSources(rawSources) {
  if (!Array.isArray(rawSources) || rawSources.length === 0) return [];
  const seen = new Set();
  const out = [];
  for (const s of rawSources) {
    const href = safeHttpUrl(s?.url);
    if (!href || seen.has(href)) continue;
    seen.add(href);
    out.push({
      href,
      label: sourceChipLabel(s, href),
      title: s?.title || href,
      trusted: Boolean(s?.trusted),
    });
  }
  return out;
}

export default function Chat({ messages, loading, playingId, activeSentence, onToggleSpeak }) {
  const hasStreamingBubble = messages.some((m) => m.role === "assistant" && m.streaming);

  if (messages.length === 0 && !loading) {
    return (
      <div className="chat-empty">
        <div className="empty-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="32" height="32" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <rect x="9" y="2" width="6" height="12" rx="3" />
            <path d="M5 10a7 7 0 0 0 14 0" />
            <line x1="12" y1="17" x2="12" y2="21" />
            <line x1="8" y1="21" x2="16" y2="21" />
          </svg>
        </div>
        <p className="empty-title">నమస్కారం! కింద మైక్ బటన్ నొక్కి తెలుగులో అడగండి:</p>
        <ul>
          <li>“రేపు వర్షం పడుతుందా?”</li>
          <li>“రెండు ఎకరాల వరి పిలక దశకు ఎంత ఎరువు వేయాలి?”</li>
          <li>“మా ప్రాంతంలో ఏ పంట వేయడం మంచిది?”</li>
          <li>దెబ్బతిన్న ఆకు ఫోటో తీసి పంపండి</li>
        </ul>
      </div>
    );
  }

  return (
    <div className="chat-list">
      {messages.map((m, idx) => {
        const isPlaying = m.id != null && playingId === m.id;
        const activeSeq =
          isPlaying && activeSentence && activeSentence.msgId === m.id
            ? activeSentence.seq
            : null;
        const showSyncedSentences =
          isPlaying && activeSeq != null && Array.isArray(m.sentences) && m.sentences.length > 0;
        const waitingForFirstToken = m.role === "assistant" && m.streaming && !m.text;
        const validSources =
          m.role === "assistant" && !m.streaming ? uniqueValidSources(m.sources) : [];

        return (
          <div key={m.id || idx} className={`msg ${m.role}`}>
            <div className={`msg-bubble${waitingForFirstToken ? " loading" : ""}`}>
              {m.photoUrl && (
                <img src={m.photoUrl} alt="పంట ఫోటో" className="msg-photo" />
              )}
              {m.role === "assistant" ? (
                waitingForFirstToken ? (
                  <>
                    <span className="typing-dots" aria-hidden="true">
                      <span />
                      <span />
                      <span />
                    </span>
                    <span>{m.statusText || "ఆలోచిస్తోంది..."}</span>
                  </>
                ) : (
                  <>
                    <div className="msg-content-row">
                      <p>
                        {showSyncedSentences
                          ? (() => {
                              const lastSent = m.sentences[m.sentences.length - 1];
                              const lastIdx =
                                lastSent && m.text ? m.text.lastIndexOf(lastSent.text) : -1;
                              const endOffset = lastIdx >= 0 ? lastIdx + lastSent.text.length : -1;
                              const remainder =
                                endOffset >= 0 && endOffset < (m.text || "").length
                                  ? m.text.slice(endOffset).trimStart()
                                  : "";
                              return (
                                <>
                                  {m.sentences.map((s, sIdx) => (
                                    <React.Fragment key={s.seq}>
                                      {sIdx > 0 ? " " : null}
                                      <span
                                        className={`sentence-span${
                                          s.seq === activeSeq ? " active" : ""
                                        }`}
                                      >
                                        {s.text}
                                      </span>
                                    </React.Fragment>
                                  ))}
                                  {remainder ? ` ${remainder}` : null}
                                </>
                              );
                            })()
                          : m.text}
                        {m.streaming && <span className="stream-cursor" aria-hidden="true" />}
                      </p>
                      <button
                        type="button"
                        className={`btn-speaker ${isPlaying ? "playing" : ""}`}
                        onClick={() => onToggleSpeak?.(m)}
                        disabled={Boolean(m.streaming && !isPlaying)}
                        aria-label={isPlaying ? "చదవడం ఆపండి" : "వినండి"}
                        aria-pressed={isPlaying}
                        title={isPlaying ? "ఆపండి" : "వినండి"}
                      >
                        {isPlaying ? (
                          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" fill="currentColor" />
                            <path className="wave wave-1" d="M15.54 8.46a5 5 0 0 1 0 7.07" />
                            <path className="wave wave-2" d="M19.07 4.93a10 10 0 0 1 0 14.14" />
                          </svg>
                        ) : (
                          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                            <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
                            <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
                          </svg>
                        )}
                      </button>
                    </div>
                    {validSources.length > 0 && (
                      <div className="msg-sources" aria-label="సమాచార మూలాలు">
                        <span className="msg-sources-label">మూలాలు:</span>
                        {validSources.map((src) => (
                          <a
                            key={src.href}
                            href={src.href}
                            target="_blank"
                            rel="noopener noreferrer"
                            className={`source-chip ${src.trusted ? "trusted" : "open"}`}
                            title={src.title}
                          >
                            {src.trusted && (
                              <svg
                                viewBox="0 0 24 24"
                                width="12"
                                height="12"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="2.6"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                                aria-hidden="true"
                              >
                                <polyline points="20 6 9 17 4 12" />
                              </svg>
                            )}
                            <span>{src.label}</span>
                          </a>
                        ))}
                      </div>
                    )}
                  </>
                )
              ) : (
                <p>{m.text}</p>
              )}
            </div>
          </div>
        );
      })}
      {loading && !hasStreamingBubble && (
        <div className="msg assistant">
          <div className="msg-bubble loading">
            <span className="typing-dots" aria-hidden="true">
              <span />
              <span />
              <span />
            </span>
            <span>ఆలోచిస్తోంది...</span>
          </div>
        </div>
      )}
    </div>
  );
}
