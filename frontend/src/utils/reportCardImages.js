const MIME_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);
const MAX_IMAGE_BYTES = 2 * 1024 * 1024;

export function resolveReportImageUrl(value, origin = globalThis.location?.origin, mediaOrigin = origin) {
  if (!value || typeof value !== "string") return null;
  try {
    const url = new URL(value, value.startsWith("/media/") ? mediaOrigin : origin);
    return (url.protocol === "https:" || url.protocol === "http:") && !url.username && !url.password
      ? url.href : null;
  } catch {
    return null;
  }
}

async function readImage(response) {
  const type = response.headers.get("content-type")?.split(";")[0]?.toLowerCase();
  const size = Number(response.headers.get("content-length"));
  if (!response.ok || !MIME_TYPES.has(type) || size > MAX_IMAGE_BYTES) {
    await response.body?.cancel();
    throw new Error("Report image is unavailable.");
  }
  if (!response.body?.getReader) return validateImage(await response.blob());
  const reader = response.body.getReader();
  const parts = [];
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > MAX_IMAGE_BYTES) {
        await reader.cancel();
        throw new Error("Report image is too large.");
      }
      parts.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  return validateImage(new Blob(parts, { type }));
}

export function isReportImage(blob) {
  return Boolean(blob?.size && blob.size <= MAX_IMAGE_BYTES && MIME_TYPES.has(blob.type));
}

function validateImage(blob) {
  if (!isReportImage(blob)) {
    throw new Error("Report image format or size is not supported.");
  }
  return blob;
}

async function withDeadline(task, signal) {
  signal?.throwIfAborted();
  const controller = new AbortController();
  const cancel = () => controller.abort();
  const timeout = setTimeout(cancel, 4500);
  signal?.addEventListener("abort", cancel, { once: true });
  try {
    return await task(controller.signal);
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener("abort", cancel);
  }
}

async function rasterImage(blob, kind, signal) {
  const source = URL.createObjectURL(blob);
  try {
    const image = await new Promise((resolve, reject) => {
      const node = new Image();
      const complete = (result, failed = false) => {
        node.onload = null;
        node.onerror = null;
        signal.removeEventListener("abort", cancel);
        if (failed) reject(result);
        else resolve(result);
      };
      const cancel = () => {
        complete(new Error("Report image did not finish loading."), true);
        node.src = "";
      };
      if (signal.aborted) { cancel(); return; }
      signal.addEventListener("abort", cancel, { once: true });
      node.onload = () => complete(node);
      node.onerror = () => complete(new Error("Report image could not be decoded."), true);
      node.src = source;
    });

    const { naturalWidth: w, naturalHeight: h } = image;
    if (!w || !h || w * h > 24_000_000) throw new Error("Unsupported report image dimensions.");
    const passport = kind === "passport";
    const scale = passport ? Math.max(320 / w, 400 / h) : Math.min(1, 384 / Math.max(w, h));
    const canvas = document.createElement("canvas");
    canvas.width = passport ? 320 : Math.max(1, Math.round(w * scale));
    canvas.height = passport ? 400 : Math.max(1, Math.round(h * scale));
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Report image could not be processed.");
    try {
      if (passport) {
        context.fillStyle = "#fff";
        context.fillRect(0, 0, canvas.width, canvas.height);
      }
      context.drawImage(image, (canvas.width - w * scale) / 2, (canvas.height - h * scale) / 2, w * scale, h * scale);
      return passport ? canvas.toDataURL("image/jpeg", 0.88) : canvas.toDataURL("image/png");
    } finally {
      canvas.width = 0;
      canvas.height = 0;
    }
  } finally {
    URL.revokeObjectURL(source);
  }
}

export async function loadReportCardImages(card, {
  signal,
  resolveUrl = resolveReportImageUrl,
  fallback,
  fetchImage = globalThis.fetch,
  rasterize = rasterImage,
  stampBlob,
} = {}) {
  const entries = [
    ["logo", card.school_logo_url, "school logo"],
    ["passport", card.student_passport_photo_url, "student passport photo"],
  ];
  const outcomes = await Promise.all(entries.map(async ([kind, value, label]) => {
    if (!value) return [kind, null, null];
    const url = resolveUrl(value);
    try {
      if (!url) throw new Error("Invalid report image URL.");
      const image = await withDeadline(async (loadSignal) => {
        const response = await fetchImage(url, {
          credentials: "omit", cache: "no-store", referrerPolicy: "no-referrer", signal: loadSignal,
        });
        return rasterize(await readImage(response), kind, loadSignal);
      }, signal);
      return [kind, image, null];
    } catch {
      signal?.throwIfAborted();
      if (fallback) {
        try {
          const image = await withDeadline(async (loadSignal) =>
            rasterize(validateImage(await fallback(kind, { signal: loadSignal })), kind, loadSignal), signal);
          return [kind, image, null];
        } catch {
          signal?.throwIfAborted();
        }
      }
      return [kind, null, label];
    }
  }));
  const images = Object.fromEntries(outcomes.map(([kind, image]) => [kind, image]));
  if (card.has_school_stamp) {
    // Use the exact authorized preview bytes. Never silently export an incomplete issuance.
    images.stamp = await withDeadline((loadSignal) =>
      rasterize(validateImage(stampBlob), "stamp", loadSignal), signal);
  }
  return {
    images,
    missing: outcomes.flatMap(([, , label]) => label ? [label] : []),
  };
}
