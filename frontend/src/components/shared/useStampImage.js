import { useEffect, useState } from "react";
import { isReportImage } from "../../utils/reportCardImages.js";

// Only a decoded, authenticated image belonging to this selection is ready to print.
export default function useStampImage(identity, load) {
  const [result, setResult] = useState(null);
  const [attempt, retry] = useState(0);
  useEffect(() => {
    if (!identity) return;
    const controller = new AbortController();
    const { signal } = controller;
    let url;
    async function fetchImage() {
      try {
        const blob = await load(signal);
        if (signal.aborted) return;
        if (!isReportImage(blob)) throw new Error("Unsupported stamp");
        url = URL.createObjectURL(blob);
        const img = new Image();
        img.src = url;
        await img.decode();
        if (img.naturalWidth < 64 || img.naturalHeight < 64 ||
            img.naturalWidth > 4000 || img.naturalHeight > 4000) throw new Error("Invalid size");
        if (!signal.aborted) setResult({ identity, attempt, url, blob });
      } catch {
        if (!signal.aborted) setResult({ identity, attempt, failed: true });
      }
    }
    fetchImage();
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [identity, load, attempt]);

  if (!identity || result?.identity !== identity || result?.attempt !== attempt) return {};
  return { ...result, retry: () => retry((value) => value + 1) };
}
