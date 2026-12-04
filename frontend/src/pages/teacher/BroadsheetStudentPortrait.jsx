import { useCallback, useEffect, useRef, useState } from "react";
import { UserRound } from "lucide-react";
import { createBroadsheetPortraitQueue } from "../../features/report-comments/broadsheetPortraitQueue.js";
import { reportCommentService } from "../../services/reportCommentService.js";
import { authSession } from "../../services/api.js";

const portraits = createBroadsheetPortraitQueue(reportCommentService.getTeacherBroadsheetPassports);
authSession.subscribeToken(() => portraits.clear());
const DIRECT_LOAD_LIMIT_MS = 2200;

function PortraitImage({ url, large, studentId, classId, sessionId, termId }) {
  const scope = { class_id: classId, academic_session_id: sessionId, academic_term_id: termId };
  const [cached] = useState(() => portraits.get(scope, studentId, url));
  const [fallback, setFallback] = useState(() => cached?.startsWith("data:image/") ? cached : null);
  const direct = cached && !cached.startsWith("data:image/") ? cached : url;
  const [failed, setFailed] = useState(false);
  const imageRef = useRef(null);
  const attempt = useRef(null);
  const directLoaded = useRef(false);
  const directFailed = useRef(false);
  const fallbackUnavailable = useRef(false);

  const recover = useCallback(async () => {
    if (!url || attempt.current || directLoaded.current || fallback) return;
    const controller = new AbortController();
    attempt.current = controller;
    const data = await portraits.request({
      class_id: classId, academic_session_id: sessionId, academic_term_id: termId,
    }, studentId, url, controller.signal);
    if (controller.signal.aborted || directLoaded.current) return;
    if (data) setFallback(data);
    else {
      fallbackUnavailable.current = true;
      if (directFailed.current) setFailed(true);
    }
  }, [classId, fallback, sessionId, studentId, termId, url]);

  useEffect(() => {
    if (!url) return undefined;
    let timer;
    let observer;
    const arm = () => { timer ??= window.setTimeout(recover, DIRECT_LOAD_LIMIT_MS); };
    if (large || !window.IntersectionObserver || !imageRef.current) arm();
    else {
      observer = new window.IntersectionObserver((entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) return;
        arm();
        observer.disconnect();
      });
      observer.observe(imageRef.current);
    }
    return () => {
      observer?.disconnect();
      window.clearTimeout(timer);
      attempt.current?.abort();
      attempt.current = null;
    };
  }, [large, recover, url]);

  return url && !failed ? (
    <img
      ref={imageRef}
      src={fallback || direct}
      alt=""
      decoding="async"
      loading={large ? "eager" : "lazy"}
      referrerPolicy="no-referrer"
      className="h-full w-full object-cover object-center"
      onLoad={() => {
        if (!fallback) {
          directLoaded.current = true;
          portraits.rememberDirect(scope, studentId, url, direct);
        }
      }}
      onError={() => {
        portraits.drop(scope, studentId, url);
        if (fallback || fallbackUnavailable.current) setFailed(true);
        else {
          directFailed.current = true;
          void recover();
        }
      }}
    />
  ) : (
    <UserRound className={large ? "h-8 w-8" : "h-4 w-4"} aria-hidden="true" />
  );
}

export default function BroadsheetStudentPortrait({ url, large = false, studentId, classId, sessionId, termId }) {
  return (
    <span
      aria-hidden="true"
      className={`grid shrink-0 place-items-center overflow-hidden border border-border bg-surface-muted text-text-muted ${large
        ? "h-24 w-[4.5rem] rounded-xl sm:h-32 sm:w-24"
        : "h-9 w-9 rounded-lg"}`}
    >
      <PortraitImage
        key={JSON.stringify([url, studentId, classId, sessionId, termId])}
        url={url} large={large} studentId={studentId} classId={classId} sessionId={sessionId} termId={termId}
      />
    </span>
  );
}
