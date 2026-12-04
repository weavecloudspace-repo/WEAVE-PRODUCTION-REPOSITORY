import { ArrowLeft } from "lucide-react";
import { Link } from "react-router-dom";
import { cn } from "../../utils/cn";

/** Use for returning from a full page, not for stepping through a wizard. */
export default function PageBackAction({ to, children, className, ...props }) {
  const style = cn(
    "inline-flex min-h-11 max-w-full shrink-0 items-center justify-center gap-2 rounded-xl border border-border bg-surface px-4 py-2 text-sm font-semibold text-text-soft shadow-sm transition-colors hover:bg-surface-muted hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2",
    className,
  );
  const content = (
    <>
      <ArrowLeft className="h-4 w-4 shrink-0" aria-hidden="true" />
      <span className="min-w-0 text-left">{children}</span>
    </>
  );
  return to ? (
    <Link to={to} className={style} {...props}>{content}</Link>
  ) : (
    <button type="button" className={style} {...props}>{content}</button>
  );
}
