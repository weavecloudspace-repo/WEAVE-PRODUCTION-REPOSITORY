import { useCallback, useLayoutEffect, useRef } from "react";
import { createAcademicRequestQueue } from "../utils/academicRequestQueue";

// One queue per data scope. Changing filters drops old queued work and aborts
// obsolete network requests; quiet updates cannot interrupt the current read.
export function useAcademicRequestQueue(key, load) {
  const loader = useRef(load);
  const current = useRef(null);
  useLayoutEffect(() => { loader.current = load; }, [load]);
  useLayoutEffect(() => {
    const queue = createAcademicRequestQueue({ load: (options) => loader.current(options) });
    current.current = { key, queue };
    return () => {
      queue.stop();
      current.current = null;
    };
  }, [key]);

  return useCallback((options) => {
    const scope = current.current;
    return scope?.key === key ? scope.queue.request(options) : Promise.resolve();
  }, [key]);
}
