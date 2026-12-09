// Foreground reads may supersede old reads; realtime hints never supersede a read.
export function createAcademicRequestQueue({
  load,
  delay = 2000,
  now = Date.now,
  setTimer = setTimeout,
  clearTimer = clearTimeout,
}) {
  let active = null;
  let pending = null;
  let timer = null;
  let lastRefresh = -Infinity;
  let stopped = false;

  function cancelTimer() {
    if (timer !== null) clearTimer(timer);
    timer = null;
  }

  async function start(options) {
    const controller = new AbortController();
    active = controller;
    if (options.quiet) lastRefresh = now();
    try {
      await load({ ...options, controller, signal: controller.signal });
    } finally {
      if (active === controller) {
        active = null;
        drain();
      }
    }
  }

  function drain() {
    if (stopped || active || !pending || timer !== null) return;
    const remaining = Math.max(0, lastRefresh + delay - now());
    if (remaining) {
      timer = setTimer(() => {
        timer = null;
        drain();
      }, remaining);
      return;
    }
    const { options, resolve } = pending;
    pending = null;
    // Loaders handle request errors in their own UI. Background failures must
    // never leave the queue blocked or cause an unhandled rejection.
    void start(options).catch(() => {}).finally(resolve);
  }

  return {
    request(options = {}) {
      if (stopped) return Promise.resolve();
      if (options.quiet && !options.priority) {
        if (!pending) {
          let resolve;
          const promise = new Promise((done) => { resolve = done; });
          pending = { options: {}, promise, resolve };
        }
        pending.options = {
          ...pending.options,
          ...options,
          refreshRoster: Boolean(pending.options.refreshRoster || options.refreshRoster),
        };
        const promise = pending.promise;
        drain();
        return promise;
      }
      cancelTimer();
      // An explicit user action wins over any earlier request. Pending hints
      // are retained so an event that arrived during a read is never lost.
      active?.abort();
      return start(options);
    },
    stop() {
      stopped = true;
      pending?.resolve();
      pending = null;
      cancelTimer();
      active?.abort();
      active = null;
    },
  };
}
