import { useCallback, useEffect, useState } from "react";

import { api, authSession } from "../../services/api";
import { realtimeClient } from "../../services/realtimeClient";
import { catchUpItems, outcomeKey } from "./jobCatchUp";

const ROOT = "/tenant-admin/job-outcomes";
const TEACHER_ROOT = "/teachers/me/student-comments/job-outcomes";
const NO_ITEMS = [];
let signedInVisit;

function currentScope() {
  const user = authSession.getUser();
  return user?.id ? JSON.stringify([user.actor_type ?? null, user.tenant_id ?? null, user.id]) : null;
}

// A visit spans dashboard route remounts, but not logout, account changes or a
// document reload. Token rotation does not erase live-notice suppression.
function getVisit() {
  const scope = currentScope();
  if (!scope) return null;
  if (signedInVisit?.scope !== scope) {
    signedInVisit = { scope, excluded: new Set(), sent: new Set(), modalShown: false };
  }
  return signedInVisit;
}

authSession.subscribeToken((token) => {
  if (!token) signedInVisit = undefined;
});

export function useNoticeDialogAvailability() {
  const [blocked, setBlocked] = useState(true);
  useEffect(() => {
    function check() {
      const dialogs = document.querySelectorAll('[role="dialog"][aria-modal="true"]:not([hidden]), dialog[open]');
      setBlocked(Array.from(dialogs).some((dialog) => !dialog.closest("[data-job-catch-up]") && dialog.getClientRects().length));
    }
    const observer = new MutationObserver(check);
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["aria-modal", "role", "hidden", "aria-hidden", "open"] });
    check();
    return () => observer.disconnect();
  }, []);
  return blocked;
}

export function useJobCatchUp(blocked, role = "admin") {
  const root = role === "teacher" ? TEACHER_ROOT : ROOT;
  const [batch, setBatch] = useState(null);
  const [snapshot, setSnapshot] = useState(null);
  const scope = currentScope();
  const [visible, setVisible] = useState(() => document.visibilityState === "visible");

  useEffect(() => {
    const update = () => setVisible(document.visibilityState === "visible");
    document.addEventListener("visibilitychange", update);
    return () => document.removeEventListener("visibilitychange", update);
  }, []);

  useEffect(() => {
    const visit = getVisit();
    if (!visit || visit.scope !== scope) return undefined;
    const controller = new AbortController();
    let request;
    const load = () => {
      if (request || visit !== signedInVisit || visit.modalShown) return;
      request = api.get(`${root}/unseen`, { signal: controller.signal }).then(({ items }) => {
        if (controller.signal.aborted || visit !== signedInVisit || scope !== currentScope()) return;
        setSnapshot({ scope, items });
      }).catch(() => {}).finally(() => { request = null; });
    };
    const stop = realtimeClient.subscribeConnection(({ status }) => {
      if (status === "reconnected") load();
    });
    load();
    return () => {
      controller.abort();
      stop();
    };
  }, [root, scope]);

  const acknowledge = useCallback((receipts) => {
    const visit = getVisit();
    if (!visit || visit.scope !== scope) return;
    const items = receipts.filter((receipt) => {
      const key = outcomeKey(receipt);
      if (!key || visit.sent.has(key)) return false;
      visit.sent.add(key);
      visit.excluded.add(key);
      return true;
    });
    if (items.length) {
      api.post(`${root}/seen`, { items }).catch(() => {
        for (const receipt of items) visit.sent.delete(outcomeKey(receipt));
      });
    }
  }, [root, scope]);

  const reserveLive = useCallback((receipt) => {
    if (!receipt) return true;
    const visit = getVisit();
    if (!visit || visit.scope !== scope) return false;
    const key = outcomeKey(receipt);
    if (visit.excluded.has(key)) return false;
    visit.excluded.add(key);
    return true;
  }, [scope]);

  useEffect(() => {
    if (snapshot?.scope !== scope || blocked || !visible) return;
    const visit = getVisit();
    if (!visit || visit.modalShown) return;
    const items = catchUpItems(snapshot.items, visit.excluded);
    if (!items.length) return;
    visit.modalShown = true;
    for (const { key } of items) visit.excluded.add(key);
    setBatch({ scope, items });
  }, [blocked, scope, snapshot, visible]);

  const items = batch?.scope === scope ? batch.items : NO_ITEMS;
  const close = useCallback(() => {
    if (!items.length) return;
    acknowledge(items.map(({ receipt }) => receipt));
    setBatch(null);
  }, [acknowledge, items]);

  const view = useCallback((receipt) => {
    acknowledge([receipt]);
    setBatch(null);
  }, [acknowledge]);

  return { items, close, view, acknowledge, reserveLive };
}
