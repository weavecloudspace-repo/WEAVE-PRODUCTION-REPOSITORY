export function createReportCardPdfFile(blob) {
  if (!blob?.size || blob.type?.toLowerCase() !== "application/pdf") {
    throw new Error("The report PDF is not available. Try again.");
  }
  return new File([blob], "weave-report-card.pdf", { type: "application/pdf" });
}

export function canShareReportCardPdf(file, device = globalThis.navigator) {
  if (!file || typeof device?.share !== "function" || typeof device?.canShare !== "function") {
    return false;
  }
  try {
    return device.canShare({ files: [file] });
  } catch {
    return false;
  }
}

export function isStandaloneReportContext(win = globalThis.window) {
  return Boolean(
    win?.navigator?.standalone ||
    win?.matchMedia?.("(display-mode: standalone)")?.matches,
  );
}
