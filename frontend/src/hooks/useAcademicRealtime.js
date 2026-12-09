import { useEffect, useEffectEvent, useState } from "react";

import { realtimeClient } from "../services/realtimeClient";
import { createAcademicEventDeduper, createAcademicRefreshScheduler, matchesAcademicChange } from "../utils/academicRealtimeScope";

export function useAcademicRealtime({ enabled = true, domains, classId, termId, studentId }, refresh) {
  const invoke = useEffectEvent(() => refresh());
  const domainKey = domains.join(",");
  useEffect(() => {
    if (!enabled) return undefined;
    const scope = { domains: domainKey.split(","), classId, termId, studentId };
    const duplicate = createAcademicEventDeduper();
    const { flush, schedule, stop } = createAcademicRefreshScheduler({
      refresh: invoke,
      visible: () => document.visibilityState !== "hidden",
      setTimer: (run, delay) => window.setTimeout(run, delay),
      clearTimer: (timer) => window.clearTimeout(timer),
    });
    const stopEvent = realtimeClient.subscribe("academic.changed", ({ data }) => {
      if (matchesAcademicChange(data, scope) && !duplicate(data.event_id)) schedule();
    });
    const stopConnection = realtimeClient.subscribeConnection(({ status }) => {
      if (status === "reconnected") schedule();
    });
    document.addEventListener("visibilitychange", flush);
    return () => {
      stopEvent();
      stopConnection();
      stop();
      document.removeEventListener("visibilitychange", flush);
    };
  }, [enabled, domainKey, classId, termId, studentId]);
}

export function useAcademicRefreshVersion(scope) {
  const [version, setVersion] = useState(0);
  useAcademicRealtime(scope, () => setVersion((value) => value + 1));
  return version;
}
