/**
 * Resize and compress a photo in the browser before uploading to /api/ask
 * so it stays well within Render free-tier memory and fast mobile uploads.
 */
export async function resizeImageFile(file, maxEdge = 1024, quality = 0.8) {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, maxEdge / Math.max(bitmap.width, bitmap.height));
  const width = Math.max(1, Math.round(bitmap.width * scale));
  const height = Math.max(1, Math.round(bitmap.height * scale));

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(bitmap, 0, 0, width, height);
  bitmap.close();

  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => {
        if (!blob) reject(new Error("Image compression failed"));
        else resolve(new File([blob], "crop.jpg", { type: "image/jpeg" }));
      },
      "image/jpeg",
      quality
    );
  });
}
