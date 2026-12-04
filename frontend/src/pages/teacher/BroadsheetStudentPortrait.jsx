import { useState } from "react";
import { UserRound } from "lucide-react";

function PortraitImage({ url, large }) {
  const [failed, setFailed] = useState(false);
  return url && !failed ? (
    <img
      src={url}
      alt=""
      decoding="async"
      loading={large ? "eager" : "lazy"}
      referrerPolicy="no-referrer"
      className="h-full w-full object-cover object-center"
      onError={() => setFailed(true)}
    />
  ) : (
    <UserRound className={large ? "h-8 w-8" : "h-4 w-4"} aria-hidden="true" />
  );
}

export default function BroadsheetStudentPortrait({ url, large = false }) {
  return (
    <span
      aria-hidden="true"
      className={`grid shrink-0 place-items-center overflow-hidden border border-border bg-surface-muted text-text-muted ${large
        ? "h-24 w-[4.5rem] rounded-xl sm:h-32 sm:w-24"
        : "h-9 w-9 rounded-lg"}`}
    >
      <PortraitImage key={url || "no-portrait"} url={url} large={large} />
    </span>
  );
}
