/**
 * Pure JS Web Audio PCM WAV recorder (16 kHz mono, 16-bit PCM).
 * Automatically stops at maxDurationSeconds (default 30s per Gnani STT limit).
 */
export function encodeWavFromFloat32(chunks, inputSampleRate, targetSampleRate = 16000) {
  let totalLen = 0;
  for (const c of chunks) totalLen += c.length;
  const merged = new Float32Array(totalLen);
  let offset = 0;
  for (const c of chunks) {
    merged.set(c, offset);
    offset += c.length;
  }

  // Downsample simply via linear averaging if browser runs at 44.1/48 kHz
  let samples = merged;
  let sampleRate = inputSampleRate;
  if (inputSampleRate > targetSampleRate) {
    const ratio = inputSampleRate / targetSampleRate;
    const newLen = Math.round(merged.length / ratio);
    samples = new Float32Array(newLen);
    let idx = 0;
    let outIdx = 0;
    while (outIdx < newLen) {
      const nextIdx = Math.round((outIdx + 1) * ratio);
      let sum = 0;
      let count = 0;
      for (let i = idx; i < nextIdx && i < merged.length; i++) {
        sum += merged[i];
        count++;
      }
      samples[outIdx] = count > 0 ? sum / count : 0;
      idx = nextIdx;
      outIdx++;
    }
    sampleRate = targetSampleRate;
  }

  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);

  const writeStr = (pos, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(pos + i, str.charCodeAt(i));
  };

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // linear PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  writeStr(36, "data");
  view.setUint32(40, samples.length * 2, true);

  let pos = 44;
  for (let i = 0; i < samples.length; i++, pos += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(pos, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }

  return new Blob([view], { type: "audio/wav" });
}
