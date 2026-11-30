// One logical refresh and one cookie-mutating operation per browser origin.
export const AUTH_SYNC_KEY = "weave:auth:coordination:v1";
const LOCK_NAME = "weave:auth:cookie-mutation:v1";
const INVALID_EPOCH = Symbol("invalid coordination record");
const COMPLETED_OPERATION_TTL_MS = 30_000;

const optionalString = (value) => value == null || (typeof value === "string" && value.length > 0);
const validRecord = (value) => value && typeof value === "object" && !Array.isArray(value)
  && Object.hasOwn(value, "epoch") && Object.hasOwn(value, "sid") && Object.hasOwn(value, "pending")
  && ["epoch", "sid", "pending", "revision"].every((field) => optionalString(value[field]))
  && (value.loggedOut === undefined || typeof value.loggedOut === "boolean")
  && (value.completed === undefined || value.completed === null || (
    typeof value.completed === "object"
    && typeof value.completed.operation === "string" && value.completed.operation.length > 0
    && Number.isFinite(value.completed.at)
  ));

export class SessionChangedError extends Error {
  constructor() {
    super("The authentication session changed. Please reopen your workspace.");
    this.name = "SessionChangedError";
  }
}

export function createAuthRefreshCoordinator({
  storage,
  locks,
  uuid,
  getToken,
  getIdentity,
  isFresh,
  transport,
  applyToken,
  onSessionChanged,
  onRejected,
  channel,
}) {
  let inFlight = null;
  let knownEpoch = null;
  const read = () => {
    try {
      const raw = storage.getItem(AUTH_SYNC_KEY);
      if (raw == null) return { epoch: null, sid: null, pending: null };
      const parsed = JSON.parse(raw);
      if (validRecord(parsed)) return parsed;
    } catch {
      // Storage is client-controlled. Never infer a valid session from corrupt state.
    }
    return { epoch: INVALID_EPOCH, sid: null, pending: null, loggedOut: true, invalid: true };
  };
  const write = (value) => {
    storage.setItem(AUTH_SYNC_KEY, JSON.stringify(value));
    knownEpoch = value.epoch;
  };
  const send = (message) => channel?.postMessage(message);
  const exclusive = (operation) => {
    if (!locks?.request) {
      return Promise.reject(new Error("Secure session coordination is unavailable in this browser."));
    }
    return locks.request(LOCK_NAME, { mode: "exclusive" }, operation);
  };
  const capture = () => read().epoch;
  const isCurrent = (epoch) => epoch !== INVALID_EPOCH && capture() === epoch;
  const assertCurrent = (epoch) => {
    if (!isCurrent(epoch)) throw new SessionChangedError();
  };
  const assertTokenCurrent = (token, epoch = capture()) => {
    const state = read();
    const sid = getIdentity(token);
    if (state.loggedOut || (state.sid && sid && state.sid !== sid)) {
      throw new SessionChangedError();
    }
    if (epoch !== state.epoch && !(epoch === null && sid && sid === state.sid)) {
      throw new SessionChangedError();
    }
  };
  knownEpoch = capture();

  function syncSession() {
    const state = read();
    const localIdentity = getIdentity(getToken());
    const changed = knownEpoch !== state.epoch;
    knownEpoch = state.epoch;
    if (state.invalid) {
      if (changed || getToken()) onSessionChanged(true);
      return;
    }
    if (changed || (getToken() && (state.loggedOut || (state.sid && localIdentity !== state.sid)))) {
      if (state.loggedOut || !state.sid || localIdentity !== state.sid) {
        onSessionChanged(Boolean(state.loggedOut));
      }
    }
  }

  if (channel) {
    channel.onmessage = ({ data }) => {
      const state = read();
      if (!data || data.epoch !== state.epoch) return;
      if (data.type === "transition") {
        syncSession();
        return;
      }
      if (
        data.type === "refresh" &&
        !state.loggedOut &&
        state.revision === data.revision &&
        getIdentity(data.token) === state.sid &&
        getIdentity(getToken()) === state.sid &&
        isFresh(data.token)
      ) {
        applyToken(data.token);
      }
    };
  }

  function refresh({ rejectedToken, force = false, trigger = "unknown" } = {}) {
    if (inFlight) {
      const rejected = rejectedToken ?? (force ? getToken() : null);
      return inFlight.then((token) => {
        if (force && rejected && token === rejected) {
          return refresh({ rejectedToken: rejected, force, trigger });
        }
        return token;
      });
    }
    const initial = read();
    const epoch = initial.epoch;
    const originalToken = getToken();
    inFlight = exclusive(async () => {
      const state = read();
      if (epoch !== state.epoch && !(epoch === null && getIdentity(originalToken) && getIdentity(originalToken) === state.sid && !state.loggedOut)) {
        syncSession();
        throw new SessionChangedError();
      }
      if (state.loggedOut) {
        const error = new Error("Session expired. Please log in again.");
        error.status = 401;
        onRejected();
        throw error;
      }
      const current = getToken();
      const identity = getIdentity(current);
      if (state.sid && identity && state.sid !== identity) {
        syncSession();
        throw new SessionChangedError();
      }
      if (rejectedToken && current && current !== rejectedToken && isFresh(current)) {
        if (getIdentity(rejectedToken) !== identity) throw new SessionChangedError();
        return current;
      }
      if (!force && !rejectedToken && current && isFresh(current)) return current;

      // A queued tab may acquire the lock before the refresh broadcast arrives.
      // Reuse the committed operation (not a bearer token) for a bounded time.
      const completedAge = Date.now() - (state.completed?.at ?? 0);
      const canAcknowledge = !state.pending
        && initial.revision !== state.revision
        && Boolean(state.sid && state.completed?.operation)
        && (!identity || identity === state.sid)
        && completedAge >= 0 && completedAge < COMPLETED_OPERATION_TTL_MS;
      const priorOperation = state.pending || (canAcknowledge ? state.completed.operation : null);
      const operation = priorOperation || uuid();
      const acknowledging = Boolean(state.completed && operation === state.completed.operation);
      const pendingState = { ...state, pending: operation };
      write(pendingState);
      try {
        const token = await transport(operation, { trigger, isRetry: Boolean(priorOperation) });
        const sid = getIdentity(token);
        if (state.sid && sid && state.sid !== sid) throw new SessionChangedError();
        const completed = {
          epoch: state.epoch,
          sid,
          pending: null,
          loggedOut: false,
          revision: acknowledging ? state.revision : uuid(),
          completed: { operation, at: acknowledging ? state.completed.at : Date.now() },
        };
        write(completed);
        applyToken(token);
        send({ type: "refresh", epoch: completed.epoch, revision: completed.revision, token });
        return token;
      } catch (error) {
        if ((error?.response?.status ?? error?.status) === 401) {
          const rejected = { epoch: uuid(), sid: null, pending: null, loggedOut: true };
          write(rejected);
          onRejected();
          send({ type: "transition", epoch: rejected.epoch });
        }
        throw error;
      }
    }).finally(() => {
      inFlight = null;
    });
    return inFlight;
  }

  // Login, logout and membership switching share the cookie lock with refresh.
  function transition(execute, apply, { logout = false, requireCurrent = false } = {}) {
    const epoch = capture();
    const originalToken = getToken();
    return exclusive(async () => {
      const previous = read();
      if (requireCurrent || (logout && !previous.loggedOut)) {
        assertTokenCurrent(originalToken, epoch);
      } else if (logout && !previous.invalid) {
        assertCurrent(epoch);
      }
      try {
        const result = await execute();
        const sid = logout ? null : getIdentity(result?.access_token);
        if (!logout && !result?.access_token) return result;
        const next = { epoch: uuid(), sid, pending: null, loggedOut: logout };
        write(next);
        apply(result);
        send({ type: "transition", epoch: next.epoch });
        return result;
      } catch (error) {
        if (logout) {
          const next = { epoch: uuid(), sid: null, pending: null, loggedOut: true };
          write(next);
          apply(null);
          send({ type: "transition", epoch: next.epoch });
        } else {
          knownEpoch = previous.epoch;
        }
        throw error;
      }
    });
  }

  return { refresh, transition, capture, isCurrent, assertCurrent, assertTokenCurrent, syncSession };
}
