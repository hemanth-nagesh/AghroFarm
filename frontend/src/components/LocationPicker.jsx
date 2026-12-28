import React, { useEffect, useRef, useState } from "react";

const GPS_SAMPLE_MS = 8000;
const GPS_TARGET_ACCURACY_M = 30;

export default function LocationPicker({ profile, onSave }) {
  const [village, setVillage] = useState(profile?.village || "");
  const [district, setDistrict] = useState(profile?.district || "");
  const [acres, setAcres] = useState(profile?.acres || "");
  const [status, setStatus] = useState("");
  const [accuracyM, setAccuracyM] = useState(null);
  const [locating, setLocating] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const watchIdRef = useRef(null);
  const timerRef = useRef(null);

  useEffect(() => {
    if (profile?.village) setVillage(profile.village);
    if (profile?.district) setDistrict(profile.district);
    if (profile?.acres) setAcres(profile.acres);
  }, [profile?.village, profile?.district, profile?.acres]);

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
      setStatus("ఖచ్చితమైన GPS సిగ్నల్ రాలేదు. దయచేసి మీ గ్రామం పేరు టైప్ చేయండి.");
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
      setStatus(`లొకేషన్ సేవ్ అయింది (±${acc} మీ.). మెరుగైన ఖచ్చితత్వం కోసం బహిరంగ ప్రదేశంలో మళ్లీ GPS నొక్కండి లేదా గ్రామం పేరు టైప్ చేయండి.`);
    } else if (acc) {
      setStatus(`లొకేషన్ సేవ్ అయింది (±${acc} మీ.).`);
    } else {
      setStatus("లొకేషన్ సేవ్ అయింది.");
    }
  };

  const handleGPS = () => {
    if (locating) return;
    if (!navigator.geolocation) {
      setStatus("ఈ ఫోన్‌లో GPS అందుబాటులో లేదు.");
      setExpanded(true);
      return;
    }

    stopWatch();
    setLocating(true);
    setAccuracyM(null);
    setStatus("ఖచ్చితమైన GPS తీసుకుంటోంది...");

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
          if (acc) setStatus(`GPS మెరుగుపడుతోంది (±${acc} మీ.)...`);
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
          setStatus("GPS అనుమతి రాలేదు. దయచేసి మీ గ్రామం పేరు టైప్ చేయండి.");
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

  const handleSubmit = async (e) => {
    e.preventDefault();
    await onSave({
      village: village.trim() || null,
      district: district.trim() || null,
      acres: acres ? Number(acres) : null,
    });
    setStatus("వివరాలు సేవ్ అయ్యాయి.");
    setExpanded(false);
  };

  const locSummary = profile?.village
    ? `${profile.village}${profile.district ? `, ${profile.district}` : ""}`
    : profile?.lat != null
      ? `GPS (${Number(profile.lat).toFixed(4)}, ${Number(profile.lon).toFixed(4)})`
      : "గ్రామం సెట్ చేయండి";

  return (
    <div className="location-card">
      <div className="location-bar">
        <span className="location-label">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M21 10c0 7-9 13-9 13S3 17 3 10a9 9 0 0 1 18 0z" />
            <circle cx="12" cy="10" r="3" />
          </svg>
          <span>{locSummary}</span>
          {accuracyM != null && (
            <span className={`location-accuracy ${accuracyM > 500 ? "low" : "good"}`}>
              ±{accuracyM}m
            </span>
          )}
        </span>
        <div className="location-actions">
          <button type="button" className="btn-chip" onClick={handleGPS} disabled={locating}>
            {locating ? "..." : "GPS"}
          </button>
          <button type="button" className="btn-chip" onClick={() => setExpanded((v) => !v)}>
            {expanded ? "మూసివేయి" : "మార్చు"}
          </button>
        </div>
      </div>

      {expanded && (
        <form className="location-form" onSubmit={handleSubmit}>
          <input
            type="text"
            placeholder="గ్రామం పేరు (ఉదా: మైసూరు / బళ్లారి)"
            value={village}
            onChange={(e) => setVillage(e.target.value)}
          />
          <input
            type="text"
            placeholder="జిల్లా (ఐచ్ఛికం)"
            value={district}
            onChange={(e) => setDistrict(e.target.value)}
          />
          <input
            type="number"
            min="0.1"
            step="0.1"
            placeholder="ఎకరాలు (ఉదా: 2)"
            value={acres}
            onChange={(e) => setAcres(e.target.value)}
          />
          <button type="submit" className="btn-primary">
            సేవ్ చేయండి
          </button>
        </form>
      )}
      {status && <p className="location-status">{status}</p>}
    </div>
  );
}
