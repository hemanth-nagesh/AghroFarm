import React from "react";

export default function TracePanel({ trace, onClose }) {
  if (!trace) return null;

  return (
    <aside className="trace-panel">
      <div className="trace-header">
        <h3>ఏజెంట్ ట్రేస్</h3>
        <button type="button" className="btn-chip" onClick={onClose}>
          మూసివేయి
        </button>
      </div>
      <p className="trace-id">Request ID: {trace.request_id}</p>
      <div className="trace-steps">
        {(trace.steps || []).map((s, i) => (
          <div key={i} className={`trace-step ${s.error ? "has-error" : ""}`}>
            <div className="trace-step-top">
              <strong>{s.step}</strong>
              <span>{s.latency_ms} ms</span>
            </div>
            <div className="trace-model">{s.model}</div>
            {s.error && <div className="trace-error">{s.error}</div>}
          </div>
        ))}
      </div>
    </aside>
  );
}
