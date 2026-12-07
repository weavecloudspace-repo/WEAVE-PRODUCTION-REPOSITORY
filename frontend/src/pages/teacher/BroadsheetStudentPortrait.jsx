import { useEffect, useRef, useState } from "react";
import { UserRound } from "lucide-react";
import { PersonIdentity } from "../../components/people/PeopleDirectory.jsx";
import { createBroadsheetPortraitQueue } from "../../features/report-comments/broadsheetPortraitQueue.js";
import { reportCommentService } from "../../services/reportCommentService.js";
import { authSession } from "../../services/api.js";

const teacherPortraits = createBroadsheetPortraitQueue(reportCommentService.getTeacherBroadsheetPassports);
const adminPortraits = createBroadsheetPortraitQueue(reportCommentService.getAdminBroadsheetPassports);
authSession.subscribeToken(() => {
  teacherPortraits.clear();
  adminPortraits.clear();
});

function useBroadsheetPortrait({ url, studentId, classId, sessionId, termId, role }) {
  const portraits = role === "admin" ? adminPortraits : teacherPortraits;
  const scope = { class_id: classId, academic_session_id: sessionId, academic_term_id: termId };
  const [src, setSrc] = useState(() => portraits.get(scope, studentId, url) || url);
  const attempt = useRef(null);
  useEffect(() => () => attempt.current?.abort(), []);

  const onLoad = () => {
    if (src && !src.startsWith("data:image/")) {
      portraits.rememberDirect(scope, studentId, url, src);
    }
  };
  const onError = async () => {
    portraits.drop(scope, studentId, url);
    if (!url || attempt.current || src?.startsWith("data:image/")) {
      setSrc(null);
      return;
    }
    const controller = new AbortController();
    attempt.current = controller;
    const recovered = await portraits.request(scope, studentId, url, controller.signal);
    if (!controller.signal.aborted) setSrc(recovered);
  };
  return { src, onLoad, onError };
}

function RosterIdentity({ name, meta, ...props }) {
  const { src, onLoad, onError } = useBroadsheetPortrait(props);
  return (
    <PersonIdentity
      name={name}
      meta={meta}
      avatarSrc={src}
      onAvatarLoad={onLoad}
      onAvatarError={onError}
    />
  );
}

function PortraitImage(props) {
  const { src, onLoad, onError } = useBroadsheetPortrait(props);
  return src ? (
    <img
      src={src}
      alt=""
      className="h-full w-full object-cover object-center"
      onLoad={onLoad}
      onError={onError}
    />
  ) : (
    <UserRound className="h-8 w-8" aria-hidden="true" />
  );
}

function portraitKey({ url, studentId, classId, sessionId, termId, role }) {
  return JSON.stringify([role, url, studentId, classId, sessionId, termId]);
}

export function BroadsheetRosterIdentity(props) {
  return <RosterIdentity key={portraitKey(props)} {...props} />;
}

export default function BroadsheetStudentPortrait(props) {
  return (
    <span aria-hidden="true"
      className="grid h-24 w-[4.5rem] shrink-0 place-items-center overflow-hidden rounded-xl border border-border bg-surface-muted text-text-muted sm:h-32 sm:w-24"
    >
      <PortraitImage key={portraitKey(props)} {...props} />
    </span>
  );
}
