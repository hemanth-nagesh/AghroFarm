import React, { useEffect, useRef, useState } from "react";
import {
  CROP_OPTIONS,
  SOIL_OPTIONS,
  WATER_OPTIONS,
  getCropLabel,
  t,
} from "../utils/i18n.js";
import { CropIcon, DomainIcon } from "./AgriIcons.jsx";

const GPS_SAMPLE_MS = 8000;
const GPS_TARGET_ACCURACY_M = 30;

function computeDasDays(sowingDateStr) {
  if (!sowingDateStr) return null;
  const parsed = new Date(`${String(sowingDateStr).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return null;
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diff = Math.floor((today.getTime() - parsed.getTime()) / (1000 * 60 * 60 * 24));
  if (diff < 0 || diff > 365) return null;
  return diff;
}

function getTodayIsoLocal() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export default function LocationPicker({ profile, lang = "te", onSave }) {
  const [village, setVillage] = useState(profile?.village || "");
  const [district, setDistrict] = useState(profile?.district || "");
  const [acres, setAcres] = useState(profile?.acres != null ? String(profile.acres) : "");
  const [crop, setCrop] = useState(profile?.crop || "");
  const [sowingDate, setSowingDate] = useState(profile?.sowing_date ? String(profile.sowing_date).slice(0, 10) : "");
  const [soil, setSoil] = useState(profile?.soil || "");
  const [water, setWater] = useState(profile?.water || "");
  const [status, setStatus] = useState("");
  const [accuracyM, setAccuracyM] = useState(null);
  const [locating, setLocating] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const watchIdRef = useRef(null);
  const timerRef = useRef(null);

  useEffect(() => {
    if (profile?.village) setVillage(profile.village);
    if (profile?.district) setDistrict(profile.district);
    if (profile?.acres != null) setAcres(String(profile.acres));
    if (profile?.crop) setCrop(profile.crop);
    if (profile?.sowing_date) setSowingDate(String(profile.sowing_date).slice(0, 10));
    if (profile?.soil) setSoil(profile.soil);
    if (profile?.water) setWater(profile.water);
  }, [profile?.village, profile?.district, profile?.acres, profile?.crop, profile?.sowing_date, profile?.soil, profile?.water]);

  const stopWatch = () => {
    if (watchIdRef.current !== null && navigator.geolocation) {
      navigator.geolocation.clearWatch(watchIdRef.current);
      watchIdRef.current = null;
    }
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };

  useEffect(() => () => stopWatch(), []);

  const finalizeGpsFix = async (bestPos) => {
    stopWatch();
    setLocating(false);
    if (!bestPos) {
      setStatus(t(lang, "gps_none"));
      setExpanded(true);
      return;
    }

    const lat = Number(bestPos.coords.latitude.toFixed(6));
    const lon = Number(bestPos.coords.longitude.toFixed(6));
    const acc = Math.round(bestPos.coords.accuracy || 0);
    setAccuracyM(acc || null);

    let resolvedVillage = "";
    let resolvedDistrict = "";
    try {
      const r = await fetch(`/api/reverse-geocode?lat=${lat}&lon=${lon}`);
      if (r.ok) {
        const geo = await r.json();
        if (geo?.ok) {
          resolvedVillage = geo.village || "";
          resolvedDistrict = geo.district || "";
        }
      }
    } catch {
      // Proceed with coordinates even if reverse-geocode is unavailable
    }

    const finalVillage = resolvedVillage || village.trim() || null;
    const finalDistrict = resolvedDistrict || district.trim() || null;
    if (resolvedVillage) setVillage(resolvedVillage);
    if (resolvedDistrict) setDistrict(resolvedDistrict);

    await onSave({
      lat,
      lon,
      village: finalVillage,
      district: finalDistrict,
    });

    if (acc && acc > 500) {
      setStatus(t(lang, "gps_saved_low", { acc }));
    } else if (acc) {
      setStatus(t(lang, "gps_saved_acc", { acc }));
    } else {
      setStatus(t(lang, "gps_saved"));
    }
  };

  const handleGPS = () => {
    if (locating) return;
    if (!navigator.geolocation) {
      setStatus(t(lang, "gps_unsupported"));
      setExpanded(true);
      return;
    }

    stopWatch();
    setLocating(true);
    setAccuracyM(null);
    setStatus(t(lang, "gps_fetching"));

    let bestPos = null;
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      finalizeGpsFix(bestPos);
    };

    timerRef.current = setTimeout(finish, GPS_SAMPLE_MS);

    watchIdRef.current = navigator.geolocation.watchPosition(
      (pos) => {
        if (!bestPos || pos.coords.accuracy < bestPos.coords.accuracy) {
          bestPos = pos;
          const acc = Math.round(pos.coords.accuracy || 0);
          if (acc) setStatus(t(lang, "gps_improving", { acc }));
        }
        if (pos.coords.accuracy <= GPS_TARGET_ACCURACY_M) {
          finish();
        }
      },
      () => {
        if (bestPos) {
          finish();
        } else if (!settled) {
          settled = true;
          stopWatch();
          setLocating(false);
          setStatus(t(lang, "gps_denied"));
          setExpanded(true);
        }
      },
      {
        enableHighAccuracy: true,
        maximumAge: 0,
        timeout: 15000,
      }
    );
  };

  const stepAcres = (delta) => {
    const cur = Number(acres) || 0;
    const next = Math.max(0.5, Math.round((cur + delta) * 2) / 2);
    setAcres(String(next));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const parsedAcres = acres ? Number(acres) : null;
    await onSave({
      village: village.trim() || null,
      district: district.trim() || null,
      acres: parsedAcres && parsedAcres > 0 ? parsedAcres : null,
      crop: crop || null,
      sowing_date: sowingDate || null,
      soil: soil || null,
      water: water || null,
    });
    setStatus(t(lang, "profile_saved"));
    setExpanded(false);
  };

  const locSummary = profile?.village
    ? `${profile.village}${profile.district ? `, ${profile.district}` : ""}`
    : profile?.lat != null
      ? `GPS (${Number(profile.lat).toFixed(3)}, ${Number(profile.lon).toFixed(3)})`
      : t(lang, "set_village");

  const hasCropChip = Boolean(profile?.crop);
  const hasAcresChip = profile?.acres != null && Number(profile.acres) > 0;
  const dasDays = computeDasDays(profile?.sowing_date);

  return (
    <div className="location-card">
      <div className="location-bar">
        <button
          type="button"
          className="location-summary-btn"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
        >
          <span className="location-label">
            <DomainIcon kind="pin" size={15} />
            <span>{locSummary}</span>
            {accuracyM != null && (
              <span className={`location-accuracy ${accuracyM > 500 ? "low" : "good"}`}>
                ±{accuracyM}m
              </span>
            )}
          </span>
        </button>
        <div className="location-actions">
          <button type="button" className="btn-chip btn-gps" onClick={handleGPS} disabled={locating}>
            {locating ? "..." : "GPS"}
          </button>
          <button
            type="button"
            className="btn-chip"
            onClick={() => setExpanded((v) => !v)}
            aria-expanded={expanded}
          >
            {expanded ? t(lang, "close") : t(lang, "edit")}
          </button>
        </div>
      </div>

      {!expanded && (hasCropChip || hasAcresChip || dasDays != null) && (
        <div className="farm-summary-pills" onClick={() => setExpanded(true)}>
          {hasCropChip && (
            <span className="farm-pill">
              <CropIcon crop={profile.crop} size={14} />
              <span>{getCropLabel(profile.crop, lang)}</span>
            </span>
          )}
          {hasAcresChip && (
            <span className="farm-pill">
              {profile.acres} {Number(profile.acres) === 1 ? t(lang, "acre_single") : t(lang, "acres_unit")}
            </span>
          )}
          {dasDays != null && (
            <span className="farm-pill">
              {t(lang, "das_pill", { n: dasDays })}
            </span>
          )}
        </div>
      )}

      {expanded && (
        <form className="farm-drawer" onSubmit={handleSubmit}>
          <div className="farm-drawer-title">{t(lang, "farm_title")}</div>

          <div className="farm-grid-2">
            <input
              type="text"
              placeholder={t(lang, "village_ph")}
              value={village}
              onChange={(e) => setVillage(e.target.value)}
            />
            <input
              type="text"
              placeholder={t(lang, "district_ph")}
              value={district}
              onChange={(e) => setDistrict(e.target.value)}
            />
          </div>

          <div className="farm-field">
            <span className="farm-field-label">{t(lang, "acres_label")}</span>
            <div className="acres-stepper">
              <button
                type="button"
                className="btn-step"
                onClick={() => stepAcres(-0.5)}
                aria-label={t(lang, "decrease_acres")}
              >
                −
              </button>
              <input
                type="number"
                min="0.1"
                step="0.5"
                inputMode="decimal"
                placeholder="2"
                value={acres}
                onChange={(e) => setAcres(e.target.value)}
                aria-label={t(lang, "acres_label")}
              />
              <button
                type="button"
                className="btn-step"
                onClick={() => stepAcres(0.5)}
                aria-label={t(lang, "increase_acres")}
              >
                +
              </button>
            </div>
          </div>

          <div className="farm-field">
            <span className="farm-field-label">{t(lang, "crop_label")}</span>
            <div className="crop-picker-grid">
              {CROP_OPTIONS.map((opt) => {
                const active = crop === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    className={`picker-chip${active ? " active" : ""}`}
                    aria-pressed={active}
                    onClick={() => setCrop(active ? "" : opt.id)}
                  >
                    <CropIcon crop={opt.id} size={18} />
                    <span>{opt[lang] || opt.te}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="farm-field">
            <span className="farm-field-label">{t(lang, "sowing_date_label")}</span>
            <input
              type="date"
              className="farm-date-input"
              max={getTodayIsoLocal()}
              value={sowingDate}
              onChange={(e) => setSowingDate(e.target.value)}
              aria-label={t(lang, "sowing_date_label")}
            />
          </div>

          <div className="farm-field">
            <span className="farm-field-label">{t(lang, "soil_label")}</span>
            <div className="soil-picker-row">
              {SOIL_OPTIONS.map((s) => {
                const active = soil === s.id;
                return (
                  <button
                    key={s.id}
                    type="button"
                    className={`soil-chip${active ? " active" : ""}`}
                    aria-pressed={active}
                    onClick={() => setSoil(active ? "" : s.id)}
                  >
                    <span className="soil-swatch" style={{ background: s.color }} aria-hidden="true" />
                    <span>{s[lang] || s.te}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="farm-field">
            <span className="farm-field-label">{t(lang, "water_label")}</span>
            <div className="water-toggle-row">
              {WATER_OPTIONS.map((w) => {
                const active = water === w.id;
                return (
                  <button
                    key={w.id}
                    type="button"
                    className={`water-chip${active ? " active" : ""}`}
                    aria-pressed={active}
                    onClick={() => setWater(active ? "" : w.id)}
                  >
                    <DomainIcon kind={w.id === "high" ? "water" : "weather"} size={15} />
                    <span>{w[lang] || w.te}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <button type="submit" className="btn-primary farm-save-btn">
            {t(lang, "save_btn")}
          </button>
        </form>
      )}
      {status && <p className="location-status">{status}</p>}
    </div>
  );
}
