import React from "react";

/** Stylized sprouting leaf emerging from a voice soundwave ring. */
export function BrandLogoIcon({ size = 34 }) {
  return (
    <svg
      viewBox="0 0 40 40"
      width={size}
      height={size}
      fill="none"
      aria-hidden="true"
      className="brand-logo-svg"
    >
      <circle cx="20" cy="20" r="18" fill="rgba(255,255,255,0.18)" stroke="rgba(255,255,255,0.5)" strokeWidth="1.5" />
      {/* Soundwave arcs */}
      <path d="M9.5 22a11 11 0 0 1 1.5-5.5" stroke="#fde68a" strokeWidth="1.8" strokeLinecap="round" opacity="0.9" />
      <path d="M30.5 22a11 11 0 0 0-1.5-5.5" stroke="#fde68a" strokeWidth="1.8" strokeLinecap="round" opacity="0.9" />
      {/* Stem */}
      <path d="M20 30V18" stroke="#ffffff" strokeWidth="2.4" strokeLinecap="round" />
      {/* Soil curve */}
      <path d="M13 30c3.5-1.5 10.5-1.5 14 0" stroke="#fde68a" strokeWidth="2" strokeLinecap="round" />
      {/* Two sprouting leaves */}
      <path d="M20 20c-6.2 0-9-4.2-9-8.8 4.8 0 9 2.8 9 8.8Z" fill="#d9f99d" stroke="#ffffff" strokeWidth="1" />
      <path d="M20 18c5.8-.3 8.8-4.2 9-8.5-4.8.2-8.8 2.8-9 8.5Z" fill="#86efac" stroke="#ffffff" strokeWidth="1" />
    </svg>
  );
}

/** Subtle panoramic farm horizon rendered along the bottom of the living header. */
export function HeaderFarmScene() {
  return (
    <svg
      className="header-scene"
      viewBox="0 0 420 74"
      preserveAspectRatio="xMidYMax slice"
      fill="none"
      aria-hidden="true"
    >
      {/* Sun glow orb */}
      <circle cx="348" cy="22" r="18" fill="rgba(253, 230, 138, 0.28)" className="scene-sun" />
      <circle cx="348" cy="22" r="10" fill="rgba(254, 240, 138, 0.45)" />
      {/* Distant rolling hill */}
      <path d="M0 54 Q70 28 155 48 T320 42 T420 50 V74 H0 Z" fill="rgba(255,255,255,0.08)" />
      {/* Near ridge */}
      <path d="M0 62 Q95 44 210 58 T420 54 V74 H0 Z" fill="rgba(0,0,0,0.12)" />
      {/* Stylized paddy stalks on left & right edges */}
      <g stroke="rgba(255,255,255,0.28)" strokeWidth="1.6" strokeLinecap="round" className="scene-stalks">
        <path d="M18 72 Q16 54 24 44" />
        <path d="M26 72 Q28 56 20 47" />
        <path d="M35 72 Q36 58 43 49" />
        <path d="M392 72 Q390 54 398 44" />
        <path d="M402 72 Q404 56 396 47" />
      </g>
      {/* Tiny drifting cloud */}
      <g fill="rgba(255,255,255,0.16)" className="scene-cloud">
        <ellipse cx="96" cy="20" rx="18" ry="6" />
        <circle cx="88" cy="17" r="7" />
        <circle cx="101" cy="15" r="8" />
      </g>
    </svg>
  );
}

/** Animated weather icon chosen from forecast summary and rainfall metrics. */
export function WeatherIcon({ summary = "", rainMm = 0, rainPct = 0, size = 48 }) {
  const s = String(summary || "").toLowerCase();
  const isStorm = s.includes("thunder") || s.includes("storm");
  const isRain = !isStorm && (s.includes("rain") || s.includes("drizzle") || s.includes("shower") || Number(rainMm) >= 1 || Number(rainPct) >= 50);
  const isCloud = !isStorm && !isRain && (s.includes("cloud") || s.includes("overcast") || s.includes("fog") || s.includes("mist") || Number(rainPct) >= 25);

  if (isStorm) {
    return (
      <svg viewBox="0 0 48 48" width={size} height={size} fill="none" aria-hidden="true" className="wx-icon wx-storm">
        <path className="wx-cloud" d="M14 28h20a7 7 0 0 0 1.4-13.8A9 9 0 0 0 18 11.5 7 7 0 0 0 14 28Z" fill="#64748b" />
        <path className="wx-bolt" d="M25 27l-5 9h5l-2 8 8-11h-5l3-6h-4Z" fill="#facc15" stroke="#ca8a04" strokeWidth="0.8" />
      </svg>
    );
  }

  if (isRain) {
    return (
      <svg viewBox="0 0 48 48" width={size} height={size} fill="none" aria-hidden="true" className="wx-icon wx-rain">
        <path className="wx-cloud" d="M13 27h22a7 7 0 0 0 1.2-13.9A9 9 0 0 0 18.5 10.5 7 7 0 0 0 13 27Z" fill="#94a3b8" />
        <line className="wx-drop wx-drop-1" x1="17" y1="31" x2="15" y2="39" stroke="#0284c7" strokeWidth="2.8" strokeLinecap="round" />
        <line className="wx-drop wx-drop-2" x1="25" y1="32" x2="23" y2="41" stroke="#0ea5e9" strokeWidth="2.8" strokeLinecap="round" />
        <line className="wx-drop wx-drop-3" x1="33" y1="31" x2="31" y2="39" stroke="#0284c7" strokeWidth="2.8" strokeLinecap="round" />
      </svg>
    );
  }

  if (isCloud) {
    return (
      <svg viewBox="0 0 48 48" width={size} height={size} fill="none" aria-hidden="true" className="wx-icon wx-partly">
        <g className="wx-sun-rays">
          <circle cx="19" cy="18" r="7" fill="#fbbf24" />
          <line x1="19" y1="6" x2="19" y2="9" stroke="#f59e0b" strokeWidth="2.4" strokeLinecap="round" />
          <line x1="9" y1="18" x2="6" y2="18" stroke="#f59e0b" strokeWidth="2.4" strokeLinecap="round" />
          <line x1="11.5" y1="10.5" x2="9.5" y2="8.5" stroke="#f59e0b" strokeWidth="2.4" strokeLinecap="round" />
          <line x1="26.5" y1="10.5" x2="28.5" y2="8.5" stroke="#f59e0b" strokeWidth="2.4" strokeLinecap="round" />
        </g>
        <path className="wx-cloud" d="M16 36h20a6.5 6.5 0 0 0 1-12.9A8.5 8.5 0 0 0 20.5 21a6.5 6.5 0 0 0-4.5 15Z" fill="#e2e8f0" stroke="#94a3b8" strokeWidth="1.4" />
      </svg>
    );
  }

  return (
    <svg viewBox="0 0 48 48" width={size} height={size} fill="none" aria-hidden="true" className="wx-icon wx-sunny">
      <g className="wx-sun-spin">
        <line x1="24" y1="5" x2="24" y2="10" stroke="#f59e0b" strokeWidth="3" strokeLinecap="round" />
        <line x1="24" y1="38" x2="24" y2="43" stroke="#f59e0b" strokeWidth="3" strokeLinecap="round" />
        <line x1="5" y1="24" x2="10" y2="24" stroke="#f59e0b" strokeWidth="3" strokeLinecap="round" />
        <line x1="38" y1="24" x2="43" y2="24" stroke="#f59e0b" strokeWidth="3" strokeLinecap="round" />
        <line x1="10.5" y1="10.5" x2="14" y2="14" stroke="#f59e0b" strokeWidth="3" strokeLinecap="round" />
        <line x1="34" y1="34" x2="37.5" y2="37.5" stroke="#f59e0b" strokeWidth="3" strokeLinecap="round" />
        <line x1="37.5" y1="10.5" x2="34" y2="14" stroke="#f59e0b" strokeWidth="3" strokeLinecap="round" />
        <line x1="14" y1="34" x2="10.5" y2="37.5" stroke="#f59e0b" strokeWidth="3" strokeLinecap="round" />
      </g>
      <circle cx="24" cy="24" r="9.5" fill="#fbbf24" stroke="#f59e0b" strokeWidth="1.5" />
    </svg>
  );
}

/** Distinct agricultural silhouette icon per crop. */
export function CropIcon({ crop = "", size = 22 }) {
  const c = String(crop || "").trim().toLowerCase();

  if (c.includes("paddy") || c.includes("rice")) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 21V4" />
        <path d="M12 8c-3-1-5-3-5-5 3 0 5 2 5 5Z" fill="#f59e0b" stroke="#b45309" />
        <path d="M12 12c3-1 5-3 5-5-3 0-5 2-5 5Z" fill="#fbbf24" stroke="#b45309" />
        <path d="M12 16c-3-1-5-3-5-5 3 0 5 2 5 5Z" fill="#f59e0b" stroke="#b45309" />
      </svg>
    );
  }
  if (c.includes("cotton")) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" aria-hidden="true">
        <path d="M12 21v-5" stroke="#166534" strokeWidth="2" strokeLinecap="round" />
        <path d="M8 16l4 2 4-2" stroke="#166534" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="9" cy="11.5" r="3.4" fill="#f8fafc" stroke="#94a3b8" strokeWidth="1.4" />
        <circle cx="15" cy="11.5" r="3.4" fill="#f8fafc" stroke="#94a3b8" strokeWidth="1.4" />
        <circle cx="12" cy="8.5" r="3.6" fill="#ffffff" stroke="#94a3b8" strokeWidth="1.4" />
      </svg>
    );
  }
  if (c.includes("chilli") || c.includes("chili")) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" aria-hidden="true">
        <path d="M15 4c0 2-1 3-2 4" stroke="#15803d" strokeWidth="2" strokeLinecap="round" />
        <path d="M14.5 7.5c3 1 3.5 5 1 9s-6.5 4.8-9 3.2c-.8-.5-.5-1.5.5-1.7 3-.5 5.2-2.5 5.2-6.5 0-2 .8-3.8 2.3-4Z" fill="#dc2626" stroke="#991b1b" strokeWidth="1.2" />
      </svg>
    );
  }
  if (c.includes("maize") || c.includes("corn")) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" aria-hidden="true">
        <ellipse cx="12" cy="11" rx="4.2" ry="7" fill="#facc15" stroke="#a16207" strokeWidth="1.4" />
        <path d="M7.5 19c1-4 2.5-6 4.5-6.5M16.5 19c-1-4-2.5-6-4.5-6.5" stroke="#15803d" strokeWidth="2" strokeLinecap="round" />
        <line x1="12" y1="5" x2="12" y2="17" stroke="#ca8a04" strokeWidth="1" opacity="0.7" />
        <line x1="8.5" y1="10" x2="15.5" y2="10" stroke="#ca8a04" strokeWidth="1" opacity="0.7" />
        <line x1="8.5" y1="13" x2="15.5" y2="13" stroke="#ca8a04" strokeWidth="1" opacity="0.7" />
      </svg>
    );
  }
  if (c.includes("groundnut") || c.includes("peanut")) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" aria-hidden="true">
        <path d="M12 3.5a4 4 0 0 1 3.2 6.4c-.6.8-.6 1.8 0 2.6a4.3 4.3 0 1 1-6.4 0c.6-.8.6-1.8 0-2.6A4 4 0 0 1 12 3.5Z" fill="#d4a373" stroke="#8b5e34" strokeWidth="1.5" />
        <circle cx="12" cy="7.5" r="1" fill="#8b5e34" opacity="0.5" />
        <circle cx="12" cy="15.5" r="1.1" fill="#8b5e34" opacity="0.5" />
      </svg>
    );
  }
  if (c.includes("redgram") || c.includes("tur") || c.includes("gram")) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" aria-hidden="true">
        <path d="M6 17C5 11 10 5 18 5c1 7-4 13-12 12Z" fill="#84cc16" stroke="#3f6212" strokeWidth="1.5" />
        <circle cx="10" cy="13.5" r="1.8" fill="#fef08a" stroke="#4d7c0f" strokeWidth="1" />
        <circle cx="13.5" cy="10" r="1.8" fill="#fef08a" stroke="#4d7c0f" strokeWidth="1" />
      </svg>
    );
  }
  if (c.includes("sugarcane")) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="#15803d" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true">
        <path d="M12 21V4" />
        <path d="M10 9h4M10 14h4" stroke="#84cc16" strokeWidth="2" />
        <path d="M12 8c3-2.5 5.5-2.5 7-1" strokeWidth="1.8" />
        <path d="M12 13c-3-2.5-5.5-2.5-7-1" strokeWidth="1.8" />
      </svg>
    );
  }
  if (c.includes("tomato")) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" aria-hidden="true">
        <circle cx="12" cy="13.5" r="7" fill="#ef4444" stroke="#991b1b" strokeWidth="1.4" />
        <path d="M12 6.5V4M9 7l3 1 3-1M10 9l2-1.5L14 9" stroke="#15803d" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  }

  // Default sprouting seedling
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="#15803d" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 21v-9" />
      <path d="M12 13c-4 0-6-3-6-6 4 0 6 2 6 6Z" fill="#86efac" />
      <path d="M12 12c4 0 6-3 6-6-4 0-6 2-6 6Z" fill="#4ade80" />
    </svg>
  );
}

/** Shared domain & UI icons. */
export function DomainIcon({ kind, size = 22 }) {
  switch (kind) {
    case "weather":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 2v2M4.9 4.9l1.4 1.4M2 12h2M19.1 4.9l-1.4 1.4" />
          <path d="M15.5 10a4 4 0 1 0-6.8 2.2" />
          <path d="M8 18h9a4 4 0 0 0 .6-7.9A5 5 0 0 0 8 11.4 3.5 3.5 0 0 0 8 18Z" />
          <path d="M10 21l-.5 1M14 21l-.5 1" />
        </svg>
      );
    case "fertilizer":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M8 3h8l-1.5 4h-5L8 3Z" />
          <path d="M6.5 7h11l1.5 11.5a2.5 2.5 0 0 1-2.5 2.5H7.5A2.5 2.5 0 0 1 5 18.5L6.5 7Z" />
          <path d="M12 11v6M9.5 13.5 12 11l2.5 2.5" />
        </svg>
      );
    case "crop":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 21v-8" />
          <path d="M7 21h10" />
          <path d="M12 14c-4.5 0-7-3.2-7-7 4.5 0 7 2.5 7 7Z" />
          <path d="M12 12c4.5 0 7-3.2 7-7-4.5 0-7 2.5-7 7Z" />
        </svg>
      );
    case "doctor":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M11 20A7 7 0 0 1 4 13C4 6 11 3 20 3c0 9-3 16-9 17Z" />
          <path d="M9 12h6M12 9v6" />
        </svg>
      );
    case "web":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M3 9h18l-1.5-5h-15L3 9Z" />
          <path d="M5 9v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9" />
          <path d="M10 13h4M10 15.5h4M12 13v5" />
        </svg>
      );
    case "camera":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M4 8V6a2 2 0 0 1 2-2h2M16 4h2a2 2 0 0 1 2 2v2M20 16v2a2 2 0 0 1-2 2h-2M8 20H6a2 2 0 0 1-2-2v-2" />
          <path d="M12 16c-3 0-4.5-2-4.5-5 3 0 4.5 1.8 4.5 5Z" />
          <path d="M12 15c2.8 0 4.5-2 4.5-5-2.8 0-4.5 1.8-4.5 5Z" />
        </svg>
      );
    case "spray":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M7 11h8v9a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1v-9Z" />
          <path d="M9 11V8h4v3" />
          <path d="M13 8h3" />
          <circle cx="19" cy="6" r="1" fill="currentColor" />
          <circle cx="20" cy="10" r="1" fill="currentColor" />
          <circle cx="17.5" cy="12" r=".8" fill="currentColor" />
        </svg>
      );
    case "water":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 3s6.5 7 6.5 11.5a6.5 6.5 0 1 1-13 0C5.5 10 12 3 12 3Z" />
        </svg>
      );
    case "shieldCheck":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 3l7 3v5c0 4.8-3 8.8-7 10-4-1.2-7-5.2-7-10V6l7-3Z" />
          <polyline points="9 12 11 14 15.5 9.5" />
        </svg>
      );
    case "shieldAlert":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 3l7 3v5c0 4.8-3 8.8-7 10-4-1.2-7-5.2-7-10V6l7-3Z" />
          <line x1="12" y1="8.5" x2="12" y2="12.5" />
          <circle cx="12" cy="16" r="0.6" fill="currentColor" />
        </svg>
      );
    case "wind":
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M3 8h11a2.5 2.5 0 1 0-2.5-2.5" />
          <path d="M3 12h15a2.5 2.5 0 1 1-2.5 2.5" />
          <path d="M3 16h8" />
        </svg>
      );
    default:
      return (
        <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M21 10c0 7-9 13-9 13S3 17 3 10a9 9 0 0 1 18 0z" />
          <circle cx="12" cy="10" r="3" />
        </svg>
      );
  }
}

/** Tiny animated seedling used while Kisan Voice is thinking. */
export function SproutThinkingIcon({ size = 24 }) {
  return (
    <svg viewBox="0 0 28 28" width={size} height={size} fill="none" aria-hidden="true" className="sprout-thinking">
      <ellipse cx="14" cy="24" rx="8" ry="2" fill="#d6c7a9" />
      <g className="sprout-stem">
        <path d="M14 23V12" stroke="#1b6e40" strokeWidth="2.3" strokeLinecap="round" />
        <path className="sprout-leaf-l" d="M14 14c-5 0-7.5-3.2-7.5-6.5 4.2 0 7.5 2.4 7.5 6.5Z" fill="#4ade80" stroke="#15803d" strokeWidth="1" />
        <path className="sprout-leaf-r" d="M14 12.5c5 0 7.5-3.2 7.5-6.5-4.2 0-7.5 2.4-7.5 6.5Z" fill="#86efac" stroke="#15803d" strokeWidth="1" />
      </g>
    </svg>
  );
}

/** 4-bar animated equalizer for transcribing & active voice playback. */
export function SoundwaveBars({ active = true, size = "sm" }) {
  return (
    <span className={`soundwave soundwave-${size}${active ? " active" : ""}`} aria-hidden="true">
      <span />
      <span />
      <span />
      <span />
    </span>
  );
}

/** Water-need droplet meter (1 = low, 2 = medium, 3 = high). */
export function WaterDroplets({ level = "medium" }) {
  const s = String(level || "").toLowerCase();
  const filled = s.includes("high") ? 3 : s.includes("low") ? 1 : 2;
  return (
    <span className="water-meter" aria-hidden="true">
      {[1, 2, 3].map((i) => (
        <svg key={i} viewBox="0 0 16 16" width="12" height="12" className={i <= filled ? "drop-on" : "drop-off"}>
          <path d="M8 2s4.5 4.8 4.5 7.8a4.5 4.5 0 0 1-9 0C3.5 6.8 8 2 8 2Z" />
        </svg>
      ))}
    </span>
  );
}
