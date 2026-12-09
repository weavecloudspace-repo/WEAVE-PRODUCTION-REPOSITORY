/** Keeps filter controls usable while making the previous rows non-interactive. */
export default function FilterListFeedback({ updating = false, label, children }) {
  return (
    <div className={updating ? "relative min-h-20" : undefined}>
      {updating ? (
        <div className="pointer-events-none absolute inset-x-0 top-0 z-20 flex justify-center px-3 pt-3">
          <div role="status" className="inline-flex items-center gap-2 rounded-lg border border-border bg-surface px-3 py-2 text-sm font-medium text-text shadow-sm">
            <span aria-hidden="true" className="h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-primary/25 border-t-primary motion-reduce:animate-none" />
            {label}
          </div>
        </div>
      ) : null}
      <div aria-busy={updating || undefined} inert={updating || undefined}
        className={updating ? "pointer-events-none opacity-40" : undefined}>
        {children}
      </div>
    </div>
  );
}
