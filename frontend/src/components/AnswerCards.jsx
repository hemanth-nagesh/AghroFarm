import React from "react";
import { CROP_OPTIONS, STAGE_OPTIONS, getCropLabel, getStageLabel, t } from "../utils/i18n.js";
import { CropIcon, DomainIcon, WaterDroplets, WeatherIcon } from "./AgriIcons.jsx";

const SPECIALIST_AGENTS = ["weather", "fertilizer", "crop", "doctor", "web"];

function fmtNum(val, digits = 1) {
  const n = Number(val);
  if (!Number.isFinite(n)) return "—";
  return Number.isInteger(n) ? String(n) : n.toFixed(digits).replace(/\.0$/, "");
}

/** Compact icon + label topic chips displayed at the top of an assistant reply. */
export function TopicBadges({ agents = [], lang = "te" }) {
  const topics = Array.isArray(agents)
    ? [...new Set(agents.filter((a) => SPECIALIST_AGENTS.includes(a)))]
    : [];
  if (topics.length === 0) return null;
  const labels = t(lang, "topics") || {};
  return (
    <div className="topic-badges">
      {topics.map((k) => (
        <span key={k} className={`topic-badge topic-${k}`}>
          <DomainIcon kind={k} size={13} />
          <span>{labels[k] || k}</span>
        </span>
      ))}
    </div>
  );
}

function WeatherCard({ data, lang }) {
  const flags = data.advice_flags || {};
  const isRange = data.mode === "range" && data.range_summary;
  const rs = data.range_summary;
  const fd = data.focus_day || {};
  const cur = data.current;

  const high = isRange ? rs.temp_max_c : fd.high_c;
  const low = isRange ? rs.temp_min_c : fd.low_c;
  const rainMm = isRange ? rs.total_rain_mm : fd.rain_mm;
  const rainPct = isRange ? rs.peak_rain_chance_pct : fd.rain_chance_pct;
  const wind = isRange ? rs.max_wind_kmh : fd.max_wind_kmh;
  const humidity = fd.humidity_avg_pct ?? cur?.humidity_pct;
  const rainWindows = t(lang, "rain_windows") || {};
  const winLabel = !isRange && fd.rain_window ? rainWindows[fd.rain_window] || "" : "";

  const periodLabel = isRange
    ? t(lang, "next_days", { n: rs.num_days || 7 })
    : data.timeframe === "today"
      ? t(lang, "today")
      : data.timeframe === "tomorrow"
        ? t(lang, "tomorrow")
        : fd.date || "";

  let banner = { cls: "safe", icon: "spray", text: t(lang, "spray_safe") };
  if (flags.heavy_rain_alert) {
    banner = { cls: "danger", icon: "shieldAlert", text: t(lang, "heavy_rain") };
  } else if (flags.avoid_spray) {
    banner = { cls: "danger", icon: "spray", text: t(lang, "avoid_spray") };
  } else if (flags.heat_stress) {
    banner = { cls: "warn", icon: "shieldAlert", text: t(lang, "heat_stress") };
  }

  const pctNum = Math.max(0, Math.min(100, Math.round(Number(rainPct) || 0)));

  return (
    <div className="agri-card wx-card">
      <div className="wx-top">
        <div className="wx-icon-wrap">
          <WeatherIcon summary={fd.summary || cur?.summary} rainMm={rainMm} rainPct={rainPct} size={46} />
        </div>
        <div className="wx-head-info">
          <div className="wx-loc">{data.location}</div>
          <div className="wx-period">
            {periodLabel}
            {isRange && rs.rainy_days_count > 0 && (
              <span className="wx-rainy-pill"> · {t(lang, "rainy_days", { n: rs.rainy_days_count })}</span>
            )}
          </div>
        </div>
        <div className="wx-temps">
          <span className="wx-high">{fmtNum(high, 0)}°</span>
          <span className="wx-low">/ {fmtNum(low, 0)}°C</span>
        </div>
      </div>

      <div className="wx-rain-bar-row">
        <span className="wx-rain-bar-label">
          {t(lang, "rain_chance")}: <strong>{pctNum}%</strong>
          {winLabel ? <span className="wx-win-pill">{winLabel}</span> : null}
        </span>
        <div className="wx-rain-track" aria-hidden="true">
          <div className="wx-rain-fill" style={{ width: `${pctNum}%` }} />
        </div>
      </div>

      <div className="wx-metrics">
        <div className="wx-metric">
          <DomainIcon kind="water" size={14} />
          <span>{fmtNum(rainMm)} {t(lang, "unit_mm")}</span>
        </div>
        <div className="wx-metric">
          <DomainIcon kind="wind" size={14} />
          <span>{fmtNum(wind, 0)} {t(lang, "unit_kmh")}</span>
        </div>
        {humidity != null && (
          <div className="wx-metric">
            <span className="wx-metric-lbl">{t(lang, "humidity_label")}</span>
            <strong>{Math.round(Number(humidity))}%</strong>
          </div>
        )}
      </div>

      <div className={`spray-banner ${banner.cls}`}>
        <span className="spray-dot" aria-hidden="true" />
        <DomainIcon kind={banner.icon} size={15} />
        <span>{banner.text}</span>
      </div>
    </div>
  );
}

function FertilizerCard({ data, lang }) {
  const total = data.total || {};
  const perAcre = data.per_acre || {};
  const bagTotal = data.bags?.total || null;
  const acres = Number(data.acres) || 1;
  const acresLabel = `${fmtNum(acres)} ${acres === 1 ? t(lang, "acre_single") : t(lang, "acres_unit")}`;

  const nutrients = [
    { key: "n_kg", symbol: "N", label: t(lang, "n_label"), cls: "npk-n" },
    { key: "p2o5_kg", symbol: "P₂O₅", label: t(lang, "p_label"), cls: "npk-p" },
    { key: "k2o_kg", symbol: "K₂O", label: t(lang, "k_label"), cls: "npk-k" },
  ];

  const bagItems = bagTotal
    ? [
        { key: "urea", label: t(lang, "urea_label"), kg: Number(bagTotal.urea_kg) || 0, bags: Number(bagTotal.urea_bags) || 0 },
        { key: "dap", label: t(lang, "dap_label"), kg: Number(bagTotal.dap_kg) || 0, bags: Number(bagTotal.dap_bags) || 0 },
        { key: "mop", label: t(lang, "mop_label"), kg: Number(bagTotal.mop_kg) || 0, bags: Number(bagTotal.mop_bags) || 0 },
      ].filter((item) => item.kg > 0)
    : [];

  return (
    <div className="agri-card fert-card">
      <div className="fert-head">
        <div className="fert-crop-badge">
          <CropIcon crop={data.crop} size={22} />
        </div>
        <div className="fert-title">
          <strong>{getCropLabel(data.crop, lang)}</strong>
          <span>
            {getStageLabel(data.stage, lang)}
            {data.inferred_das != null ? ` · ${t(lang, "das_pill", { n: data.inferred_das })}` : ""}
          </span>
        </div>
        <span className="fert-acres-pill">{acresLabel}</span>
      </div>

      <div className="npk-grid">
        {nutrients.map((n) => (
          <div key={n.key} className={`npk-tile ${n.cls}`}>
            <span className="npk-symbol">{n.symbol}</span>
            <strong className="npk-val">{fmtNum(total[n.key])}</strong>
            <span className="npk-unit">{t(lang, "unit_kg")} · {n.label}</span>
            {acres !== 1 && perAcre[n.key] != null && (
              <span className="npk-per">{t(lang, "per_acre")}: {fmtNum(perAcre[n.key])}</span>
            )}
          </div>
        ))}
      </div>

      {bagItems.length > 0 && (
        <div className="fert-bags-wrap">
          <span className="fert-bags-title">{t(lang, "bags_section_title")}</span>
          <div className="fert-bags-grid">
            {bagItems.map((b) => (
              <div key={b.key} className="fert-bag-tile">
                <span className="fert-bag-name">{b.label}</span>
                <strong className="fert-bag-kg">{fmtNum(b.kg)} {t(lang, "unit_kg")}</strong>
                <span className="fert-bag-count">
                  {fmtNum(b.bags, 2)} {b.bags === 1 ? t(lang, "bag_unit") : t(lang, "bags_unit")}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className={`verify-pill ${data.reviewed ? "ok" : "warn"}`}>
        <DomainIcon kind={data.reviewed ? "shieldCheck" : "shieldAlert"} size={14} />
        <span>{data.reviewed ? t(lang, "verified") : t(lang, "verify_officer")}</span>
      </div>
    </div>
  );
}

function CropAdvisorCard({ data, lang }) {
  const recs = Array.isArray(data.recommendations) ? data.recommendations.slice(0, 3) : [];
  if (recs.length === 0) return null;
  const waterLabels = t(lang, "water_need") || {};

  const normWater = (w) => {
    const s = String(w || "").toLowerCase();
    if (s.includes("high")) return "high";
    if (s.includes("low")) return "low";
    return "medium";
  };

  return (
    <div className="agri-card crop-card">
      <div className="card-kicker">
        <DomainIcon kind="crop" size={14} />
        <span>{t(lang, "crop_recs_title")}</span>
      </div>
      <div className="crop-list">
        {recs.map((rec, idx) => {
          const wKey = normWater(rec.water_need);
          return (
            <div key={`${rec.crop}-${idx}`} className="crop-row">
              <div className="crop-row-icon">
                <CropIcon crop={rec.crop} size={22} />
              </div>
              <div className="crop-row-body">
                <div className="crop-row-top">
                  <strong>{getCropLabel(rec.crop, lang)}</strong>
                  {rec.water_need && (
                    <span className="crop-water-tag">
                      <WaterDroplets level={wKey} />
                      <span>{waterLabels[wKey] || rec.water_need}</span>
                    </span>
                  )}
                </div>
                {rec.reason && <p>{rec.reason}</p>}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function DoctorCard({ data, lang, onRetakePhoto }) {
  if (data.image_clear === false) {
    const tips = t(lang, "retake_tips") || [];
    return (
      <div className="agri-card doc-card doc-retake">
        <div className="doc-retake-head">
          <DomainIcon kind="camera" size={20} />
          <strong>{t(lang, "retake_title")}</strong>
        </div>
        <div className="retake-tips">
          {tips.map((tip) => (
            <span key={tip} className="retake-tip-pill">{tip}</span>
          ))}
        </div>
        {onRetakePhoto && (
          <button type="button" className="btn-retake" onClick={onRetakePhoto}>
            <DomainIcon kind="camera" size={18} />
            <span>{t(lang, "retake_btn")}</span>
          </button>
        )}
      </div>
    );
  }

  const conf = String(data.confidence || "low").toLowerCase();
  const level = conf === "high" ? 3 : conf === "medium" ? 2 : 1;
  const confLabels = t(lang, "confidence") || {};

  return (
    <div className="agri-card doc-card">
      <div className="doc-top">
        <div className="doc-badge-icon">
          <DomainIcon kind="doctor" size={18} />
        </div>
        <div className="doc-issue-block">
          <span className="doc-kicker">{t(lang, "doctor_issue")}</span>
          <strong>{data.likely_issue}</strong>
        </div>
      </div>

      <div className="conf-row">
        <span className="conf-label">{t(lang, "confidence_label")}:</span>
        <span className="conf-bars" aria-hidden="true">
          {[1, 2, 3].map((i) => (
            <span key={i} className={`conf-seg${i <= level ? ` on level-${level}` : ""}`} />
          ))}
        </span>
        <strong className={`conf-text level-${level}`}>{confLabels[conf] || conf}</strong>
      </div>

      {data.next_step && (
        <div className="doc-next-step">
          <span className="doc-next-kicker">{t(lang, "next_step")}</span>
          <p>{data.next_step}</p>
        </div>
      )}
    </div>
  );
}

/** Renders all structured agricultural visual cards attached to an assistant message. */
export function AnswerCards({ cards, lang = "te", onRetakePhoto }) {
  if (!cards || typeof cards !== "object") return null;
  const hasAny = cards.weather || cards.fertilizer || cards.crop || cards.doctor;
  if (!hasAny) return null;

  return (
    <div className="answer-cards">
      {cards.weather && <WeatherCard data={cards.weather} lang={lang} />}
      {cards.fertilizer && <FertilizerCard data={cards.fertilizer} lang={lang} />}
      {cards.crop && <CropAdvisorCard data={cards.crop} lang={lang} />}
      {cards.doctor && <DoctorCard data={cards.doctor} lang={lang} onRetakePhoto={onRetakePhoto} />}
    </div>
  );
}

/** One-tap follow-up chips for missing crop or growth stage questions. */
export function FollowupChips({ followup, lang = "te", disabled, onSelect }) {
  if (!followup || !followup.kind) return null;

  if (followup.kind === "stage") {
    const isPaddy = String(followup.crop || "").toLowerCase() === "paddy";
    const stageIds = isPaddy
      ? ["basal", "tillering", "panicle_initiation", "flowering"]
      : ["basal", "vegetative", "flowering"];
    const cropLabel = followup.crop ? getCropLabel(followup.crop, lang) : "";

    return (
      <div className="followup-chips">
        <span className="followup-hint">{t(lang, "followup_stage_hint")}</span>
        <div className="followup-row">
          {stageIds.map((sid) => {
            const opt = STAGE_OPTIONS.find((s) => s.id === sid);
            const label = opt ? opt[lang] || opt.te : sid;
            const query = cropLabel ? `${cropLabel} ${label}` : label;
            return (
              <button
                key={sid}
                type="button"
                className="followup-chip"
                disabled={disabled}
                onClick={() => onSelect?.(query)}
              >
                {label}
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  // crop or crop_and_stage
  const quickCrops = CROP_OPTIONS.slice(0, 6);
  return (
    <div className="followup-chips">
      <span className="followup-hint">{t(lang, "followup_crop_hint")}</span>
      <div className="followup-row">
        {quickCrops.map((c) => {
          const label = c[lang] || c.te;
          return (
            <button
              key={c.id}
              type="button"
              className="followup-chip with-icon"
              disabled={disabled}
              onClick={() => onSelect?.(label)}
            >
              <CropIcon crop={c.id} size={16} />
              <span>{label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
