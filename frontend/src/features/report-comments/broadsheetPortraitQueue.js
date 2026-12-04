const BATCH_LIMIT = 6;
const CACHE_TTL_MS = 4 * 60 * 1000;
const MAX_CACHE_BYTES = 16 * 1024 * 1024;
const MAX_ENTRIES = 64;
const DATA_IMAGE = /^data:image\/(?:png|jpeg|webp);base64,/u;

function scopeKey(scope) {
  return JSON.stringify([scope.class_id, scope.academic_session_id, scope.academic_term_id]);
}

function keyFor(scope, id, directUrl) {
  try {
    const url = new URL(directUrl, "https://relative.invalid");
    // A freshly signed URL for the same object should hit the same cache.
    if (!id || !directUrl || !["https:", "http:"].includes(url.protocol)) return null;
    return JSON.stringify([scopeKey(scope), id, url.origin, url.pathname]);
  } catch {
    return null;
  }
}

export function createBroadsheetPortraitQueue(fetchBatch, { delay = 40, ttl = CACHE_TTL_MS } = {}) {
  const pending = new Map();
  const cache = new Map();
  let cachedBytes = 0;
  let generation = 0;

  function drop(key) {
    const entry = cache.get(key);
    if (!entry) return;
    clearTimeout(entry.timer);
    cachedBytes -= entry.size;
    cache.delete(key);
  }

  function remember(key, value) {
    const size = value.length * 2;
    if (!key || size > MAX_CACHE_BYTES || cache.get(key)?.value === value) return;
    drop(key);
    while (cache.size >= MAX_ENTRIES || cachedBytes + size > MAX_CACHE_BYTES) {
      drop(cache.keys().next().value);
    }
    const timer = setTimeout(() => drop(key), ttl);
    timer.unref?.();
    cache.set(key, { value, size, timer, expires: Date.now() + ttl });
    cachedBytes += size;
  }

  function get(scope, id, directUrl) {
    const entry = cache.get(keyFor(scope, id, directUrl));
    return entry && entry.expires > Date.now() ? entry.value : null;
  }

  async function flush(key, state) {
    if (pending.get(key) === state) pending.delete(key);
    const active = (waiter) => !waiter.signal?.aborted && state.generation === generation;
    const ids = [...state.entries].filter(([, waiters]) => waiters.some(active));
    for (const [id, waiters] of state.entries) {
      if (!ids.some(([activeId]) => activeId === id)) waiters.forEach(({ resolve }) => resolve(null));
    }
    for (let index = 0; index < ids.length; index += BATCH_LIMIT) {
      const segment = ids.slice(index, index + BATCH_LIMIT);
      const batch = segment.filter(([, waiters]) => waiters.some(active));
      let photos = null;
      if (batch.length) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 8500);
        try {
          const response = await fetchBatch(
            { ...state.scope, student_ids: batch.map(([id]) => id) }, { signal: controller.signal },
          );
          photos = response?.portrait_data_urls;
        } catch {
          // Failed images remain placeholders without breaking the roster.
        } finally {
          clearTimeout(timer);
        }
      }
      for (const [id, waiters] of segment) {
        const photo = photos?.[id];
        const data = typeof photo === "string" && DATA_IMAGE.test(photo) ? photo : null;
        for (const w of waiters) {
          const image = active(w) ? data : null;
          if (image) remember(w.cacheKey, image);
          w.resolve(image);
        }
      }
    }
  }

  function request(scope, id, directUrl, signal) {
    const cacheKey = keyFor(scope, id, directUrl);
    if (signal?.aborted || !cacheKey || !scope.class_id || !scope.academic_session_id || !scope.academic_term_id) {
      return Promise.resolve(null);
    }
    const cached = get(scope, id, directUrl);
    if (cached && DATA_IMAGE.test(cached)) return Promise.resolve(cached);
    const key = scopeKey(scope);
    let state = pending.get(key);
    if (!state) {
      state = { entries: new Map(), scope, generation };
      pending.set(key, state);
      setTimeout(() => void flush(key, state), delay);
    }
    return new Promise((resolve) => {
      const waiters = state.entries.get(id) || [];
      waiters.push({ resolve, signal, cacheKey });
      state.entries.set(id, waiters);
    });
  }

  return {
    request,
    get,
    rememberDirect(scope, id, directUrl, loadedUrl) {
      remember(keyFor(scope, id, directUrl), loadedUrl);
    },
    drop(scope, id, directUrl) {
      drop(keyFor(scope, id, directUrl));
    },
    clear() {
      generation++;
      for (const key of cache.keys()) drop(key);
      pending.clear();
    },
  };
}
