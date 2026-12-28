import React, { useState } from "react";

export default function LocationPicker({ profile, onSave }) {
  const [village, setVillage] = useState(profile?.village || "");
  const [district, setDistrict] = useState(profile?.district || "");
  const [acres, setAcres] = useState(profile?.acres || "");
  const [status, setStatus] = useState("");
  const [expanded, setExpanded] = useState(false);

  const handleGPS = () => {
    setStatus("GPS తీసుకుంటోంది...");
    if (!navigator.geolocation) {
      setStatus("ఈ ఫోన్‌లో GPS అందుబాటులో లేదు.");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const update = {
          lat: Number(pos.coords.latitude.toFixed(5)),
          lon: Number(pos.coords.longitude.toFixed(5)),
          village: village.trim() || undefined,
          district: district.trim() || undefined,
        };
        await onSave(update);
        setStatus("లొకేషన్ సేవ్ అయింది.");
      },
      () => {
        setStatus("GPS అనుమతి రాలేదు. దయచేసి మీ గ్రామం పేరు టైప్ చేయండి.");
        setExpanded(true);
      },
      { timeout: 10000 }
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
      ? `GPS (${Number(profile.lat).toFixed(2)}, ${Number(profile.lon).toFixed(2)})`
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
        </span>
        <div className="location-actions">
          <button type="button" className="btn-chip" onClick={handleGPS}>
            GPS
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
            placeholder="గ్రామం పేరు (ఉదా: గుంటూరు)"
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
