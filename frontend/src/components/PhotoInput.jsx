import React, { useRef } from "react";
import { t } from "../utils/i18n.js";
import { resizeImageFile } from "../utils/imageResize.js";

export default function PhotoInput({ hasPhoto, lang = "te", inputRef: externalRef, onSelect, onError, disabled }) {
  const localRef = useRef(null);
  const inputRef = externalRef || localRef;

  const handleChange = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    onError?.("");
    try {
      const resized = await resizeImageFile(file, 1024, 0.8);
      onSelect(resized);
    } catch {
      onError?.(t(lang, "photo_error"));
    }
  };

  return (
    <div className="photo-input">
      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        capture="environment"
        hidden
        onChange={handleChange}
      />
      <button
        type="button"
        className={`btn-icon btn-camera ${hasPhoto ? "active" : ""}`}
        onClick={() => inputRef.current?.click()}
        disabled={disabled}
        aria-label={t(lang, "photo_aria")}
        title={t(lang, "photo_title")}
      >
        <svg viewBox="0 0 24 24" width="23" height="23" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" />
          <circle cx="12" cy="13" r="4" />
        </svg>
      </button>
    </div>
  );
}
