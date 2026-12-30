import React from "react";
import { getTimeOfDay, t } from "../utils/i18n.js";
import {
  BrandLogoIcon,
  DomainIcon,
  SoundwaveBars,
  SproutThinkingIcon,
} from "./AgriIcons.jsx";
import { AnswerCards, FollowupChips, TopicBadges } from "./AnswerCards.jsx";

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

function localGuideLabel(rawUrl, fallbackTitle, lang) {
  const cleaned = String(rawUrl || "")
    .replace(/^file:\/\//i, "")
    .replace(/\.(md|pdf|txt)$/i, "")
    .trim();
  return cleaned || fallbackTitle || t(lang, "local_guide_badge");
}

function uniqueValidSources(rawSources, lang = "te") {
  if (!Array.isArray(rawSources) || rawSources.length === 0) return [];
  const seen = new Set();
  const out = [];
  for (const s of rawSources) {
    const rawUrl = String(s?.url || "").trim();
    if (!rawUrl || seen.has(rawUrl)) continue;
    if (/^file:\/\//i.test(rawUrl)) {
      seen.add(rawUrl);
      out.push({
        key: rawUrl,
        href: null,
        label: localGuideLabel(rawUrl, s?.title, lang),
        title: s?.title || rawUrl,
        trusted: true,
        local: true,
      });
      continue;
    }
    const href = safeHttpUrl(rawUrl);
    if (!href) continue;
    seen.add(href);
    out.push({
      key: href,
      href,
      label: sourceChipLabel(s, href),
      title: s?.title || href,
      trusted: Boolean(s?.trusted),
      local: false,
    });
  }
  return out;
}

export default function Chat({
  messages,
  loading,
  playingId,
  lang = "te",
  onToggleSpeak,
  onPickPrompt,
  onOpenCamera,
}) {
  const hasStreamingBubble = messages.some((m) => m.role === "assistant" && m.streaming);

  if (messages.length === 0 && !loading) {
    const tod = getTimeOfDay();
    const greetingKey = `greeting_${tod}`;
    const tiles = t(lang, "tiles") || [];

    return (
      <div className="welcome-hub">
        <div className="welcome-banner">
          <div className="welcome-logo">
            <BrandLogoIcon size={38} />
          </div>
          <div className="welcome-text">
            <p className="welcome-greeting">{t(lang, greetingKey)}</p>
            <p className="welcome-sub">{t(lang, "hub_hint")}</p>
          </div>
        </div>

        <div className="hub-grid">
          {tiles.map((tile) => (
            <button
              key={tile.id}
              type="button"
              className={`hub-tile hub-tile-${tile.id}`}
              onClick={() => onPickPrompt?.(tile.prompt)}
            >
              <span className="hub-tile-icon">
                <DomainIcon kind={tile.icon} size={24} />
              </span>
              <span className="hub-tile-title">{tile.title}</span>
              <span className="hub-tile-sub">{tile.subtitle}</span>
            </button>
          ))}
        </div>

        <button type="button" className="scan-cta-card" onClick={() => onOpenCamera?.()}>
          <span className="scan-cta-icon">
            <DomainIcon kind="camera" size={26} />
          </span>
          <span className="scan-cta-copy">
            <strong>{t(lang, "scan_cta_title")}</strong>
            <span>{t(lang, "scan_cta_sub")}</span>
          </span>
          <span className="scan-cta-arrow" aria-hidden="true">›</span>
        </button>
      </div>
    );
  }

  return (
    <div className="chat-list">
      {messages.map((m, idx) => {
        const isPlaying = m.id != null && playingId === m.id;
        const waitingForFirstToken = m.role === "assistant" && m.streaming && !m.text;
        const validSources =
          m.role === "assistant" && !m.streaming ? uniqueValidSources(m.sources, lang) : [];
        const isLatestMessage = idx === messages.length - 1;
        const nextMsg = messages[idx + 1];
        const isScanningPhoto =
          m.role === "user" &&
          Boolean(m.photoUrl) &&
          loading &&
          nextMsg?.role === "assistant" &&
          nextMsg?.streaming;

        return (
          <div key={m.id || idx} className={`msg ${m.role}`}>
            <div className={`msg-bubble${waitingForFirstToken ? " loading" : ""}`}>
              {m.photoUrl && (
                <div className={`msg-photo-wrap${isScanningPhoto ? " scanning" : ""}`}>
                  <img src={m.photoUrl} alt={t(lang, "photo_alt")} className="msg-photo" />
                  {isScanningPhoto && (
                    <>
                      <span className="scan-line" aria-hidden="true" />
                      <span className="scan-badge">{t(lang, "scanning_badge")}</span>
                    </>
                  )}
                </div>
              )}

              {m.role === "assistant" ? (
                waitingForFirstToken ? (
                  <div className="thinking-row">
                    {m.statusStage === "transcribing" ? (
                      <SoundwaveBars active size="md" />
                    ) : (
                      <SproutThinkingIcon size={26} />
                    )}
                    <span className="thinking-label">
                      {m.statusText || t(lang, "stage_thinking")}
                    </span>
                  </div>
                ) : (
                  <>
                    <TopicBadges agents={m.agents} lang={lang} />

                    <AnswerCards
                      cards={m.cards}
                      lang={lang}
                      onRetakePhoto={onOpenCamera}
                    />

                    <p className="msg-answer-text">
                      {m.text}
                      {m.streaming && <span className="stream-cursor" aria-hidden="true" />}
                    </p>

                    <div className="msg-action-row">
                      <button
                        type="button"
                        className={`btn-listen-pill${isPlaying ? " playing" : ""}`}
                        onClick={() => onToggleSpeak?.(m)}
                        disabled={Boolean(m.streaming && !isPlaying)}
                        aria-label={isPlaying ? t(lang, "stop") : t(lang, "listen")}
                        aria-pressed={isPlaying}
                      >
                        {isPlaying ? (
                          <SoundwaveBars active size="sm" />
                        ) : (
                          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                            <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
                            <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
                          </svg>
                        )}
                        <span>{isPlaying ? t(lang, "stop") : t(lang, "listen")}</span>
                      </button>
                    </div>

                    {isPlaying && <span className="playback-bar" aria-hidden="true" />}

                    {validSources.length > 0 && (
                      <div className="msg-sources" aria-label={t(lang, "sources")}>
                        <span className="msg-sources-label">{t(lang, "sources")}</span>
                        {validSources.map((src) =>
                          src.local ? (
                            <span
                              key={src.key}
                              className="source-chip trusted local"
                              title={src.title}
                            >
                              <svg
                                viewBox="0 0 24 24"
                                width="12"
                                height="12"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="2.2"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                                aria-hidden="true"
                              >
                                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                                <polyline points="14 2 14 8 20 8" />
                              </svg>
                              <span>{src.label}</span>
                            </span>
                          ) : (
                            <a
                              key={src.key}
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
                          )
                        )}
                      </div>
                    )}
                  </>
                )
              ) : (
                <p>{m.text}</p>
              )}
            </div>

            {m.role === "assistant" &&
              isLatestMessage &&
              !m.streaming &&
              m.cards?.followup && (
                <FollowupChips
                  followup={m.cards.followup}
                  lang={lang}
                  disabled={loading}
                  onSelect={(val) => onPickPrompt?.(val)}
                />
              )}
          </div>
        );
      })}

      {loading && !hasStreamingBubble && (
        <div className="msg assistant">
          <div className="msg-bubble loading">
            <div className="thinking-row">
              <SproutThinkingIcon size={26} />
              <span className="thinking-label">{t(lang, "stage_thinking")}</span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
