import { ArrowLeft, LockKeyhole, Stamp, Trash2, Upload } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import DashboardLayout from "../../components/layout/DashboardLayout";
import useStampImage from "../../components/shared/useStampImage";
import Button from "../../components/ui/Button";
import { getErrorMessage } from "../../services/api";
import { reportCardService } from "../../services/reportCardService";
import { isReportImage } from "../../utils/reportCardImages";
import { stampCaption } from "../../utils/schoolStamp";

export default function SchoolStampPage() {
  const { state } = useLocation();
  const chooser = useRef(null);
  const [selection, setSelection] = useState(null);
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [revision, reload] = useState(0);
  const id = selection?.asset_id;
  const enabled = selection?.enabled;
  const load = useCallback((signal) => file || reportCardService.getStampImage(id, signal), [file, id]);
  const image = useStampImage(file || id, load);

  useEffect(() => {
    const controller = new AbortController();
    reportCardService.getStamp(controller.signal).then((result) => {
      if (!controller.signal.aborted) setSelection(result);
    }).catch((err) => {
      if (!controller.signal.aborted) setError(getErrorMessage(err, "Could not load the school stamp."));
    });
    return () => controller.abort();
  }, [revision]);

  function choose(event) {
    const next = event.target.files?.[0];
    event.target.value = "";
    if (!next) return;
    setMessage("");
    setRemoving(false);
    setFile(isReportImage(next) ? next : null);
    setError(isReportImage(next) ? "" : "Choose a PNG, JPG or WebP image up to 2 MB.");
  }

  async function update(action, success) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await action();
      setSelection(result);
      setFile(null);
      setRemoving(false);
      setMessage(success);
    } catch (err) {
      setError(getErrorMessage(err, "Could not save the stamp. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <DashboardLayout role="admin" title="School Stamp">
      <div className="mx-auto max-w-5xl space-y-5">
        <Link className="inline-flex min-h-10 items-center gap-2 text-sm font-semibold text-primary"
          to={{ pathname: "/admin/academic/report-cards", search: state?.search || "" }}>
          <ArrowLeft size={16} aria-hidden="true" /> Back to Report Cards
        </Link>
        <section className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-xl font-bold text-text">Report card stamp</h2>
            <p className="mt-1 text-sm text-text-muted">Add your school’s signed stamp below the principal’s comment.</p>
          </div>
          {selection && <span className={`rounded-full px-3 py-1 text-sm font-semibold ${enabled ? "bg-primary-soft text-primary" : "bg-surface-muted text-text-muted"}`}>
            {enabled ? "Active" : id ? "Inactive" : "No stamp"}
          </span>}
        </section>
        {error && <div role="alert" className="text-sm text-error">{error} <Button variant="outline" size="sm" disabled={busy} onClick={() => {
          setSelection(null); setFile(null); setRemoving(false); setError(""); reload((n) => n + 1);
        }}>Reload</Button></div>}
        {message && <p role="status" className="text-sm font-semibold text-primary">{message}</p>}
        {!selection && !error && <p role="status">Loading school stamp…</p>}
        {selection && <div className="grid min-w-0 gap-5 lg:grid-cols-2">
          <section className="min-w-0 space-y-5 rounded-2xl border border-border bg-surface p-5 shadow-sm">
            <h3 className="font-semibold text-text">{id ? "Manage stamp" : "Upload a stamp"}</h3>
            <input hidden type="file" ref={chooser} accept="image/png,image/jpeg,image/webp" onChange={choose} aria-label="Stamp image" />
            <button type="button" disabled={busy} onClick={() => chooser.current?.click()}
              className="flex min-h-36 w-full flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-primary/40 bg-primary-soft/40 p-4 text-sm hover:border-primary">
              <Upload aria-hidden="true" className="text-primary" />
              <span className="font-semibold text-primary">{file ? "Choose another image" : id ? "Replace stamp" : "Choose stamp image"}</span>
              <span className="max-w-full truncate text-text-muted">{file?.name || "PNG, JPG or WebP · Up to 2 MB"}</span>
            </button>
            <p className="text-sm leading-6 text-text-muted">
              Use a transparent or plain white background. Weave keeps your image as uploaded.
              Leave the date blank. Weave adds the school’s publication date automatically.
            </p>
            {file ? (
              <div className="flex flex-wrap gap-2">
                <Button disabled={busy || !image.url} onClick={() => update(() => reportCardService.saveStamp(file, id), "Stamp saved and activated.")}>
                  {busy ? "Saving…" : id ? "Replace and activate" : "Save and activate"}
                </Button>
                <Button disabled={busy} variant="outline" onClick={() => { setFile(null); setError(""); }}>Cancel</Button>
              </div>
            ) : id && (removing ? (
              <div className="space-y-3 rounded-xl border border-error/40 p-4" role="group" aria-label="Confirm stamp removal">
                <p className="text-sm">Remove this stamp? You’ll need to upload it again to use it on future reports.</p>
                <div className="flex flex-wrap gap-2">
                  <Button variant="danger" disabled={busy} onClick={() => update(() => reportCardService.removeStamp(id), "Stamp removed.")}>Confirm removal</Button>
                  <Button variant="outline" disabled={busy} onClick={() => setRemoving(false)}>Cancel</Button>
                </div>
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                <Button disabled={busy || (!enabled && !image.url)} variant={enabled ? "outline" : "primary"}
                  onClick={() => update(() => reportCardService.toggleStamp(id, !enabled), enabled ? "Stamp deactivated." : "Stamp activated.")}>
                  {enabled ? "Deactivate" : "Activate"}
                </Button>
                <Button disabled={busy} variant="ghost" className="text-error" onClick={() => setRemoving(true)}>
                  <Trash2 aria-hidden="true" size={16} /> Remove
                </Button>
              </div>
            ))}
            <p className="flex gap-2 border-t border-border pt-4 text-xs leading-5 text-text-muted">
              <LockKeyhole size={16} className="shrink-0" aria-hidden="true" />
              Only school administrators can manage the stamp. Published reports and jobs already publishing keep their original stamp.
            </p>
          </section>
          <section className="min-w-0 space-y-4 rounded-2xl border border-border bg-surface-muted/50 p-5">
            <h3 className="font-semibold text-text">Report card preview</h3>
            <div className="rounded-xl border border-border bg-white p-5 text-slate-900 shadow-sm">
              <h4 className="text-sm font-bold">Principal’s comment</h4>
              <p className="mt-2 text-sm text-slate-600">A good performance this term. Keep it up!</p>
              <div className="mt-5 flex min-h-36 items-center justify-center">
                {image.url ? <img src={image.url} className="max-h-36 max-w-full object-contain" alt="School stamp preview" />
                  : image.failed ? <div role="alert" className="text-sm">{file ? "Choose a readable image between 64 and 4000 pixels on each side." :
                    <button type="button" className="underline" onClick={image.retry}>Stamp unavailable. Retry</button>}</div>
                    : file || id ? <span role="status">Loading preview…</span>
                    : <div className="text-center text-sm text-slate-500"><Stamp aria-hidden="true" size={34} className="mx-auto mb-2" />Your stamp will appear here</div>}
              </div>
              <p className="mt-3 text-center text-sm font-bold">{stampCaption("2026-12-17")}</p>
              <p className="mt-1 text-center text-xs text-slate-500">Sample date</p>
            </div>
            <p className="text-sm text-text-muted">{file ? "Unsaved preview. Your current settings still apply." : enabled ? "Newly published reports will include this stamp." : "Newly published reports won’t show a stamp."}</p>
          </section>
        </div>}
      </div>
    </DashboardLayout>
  );
}
