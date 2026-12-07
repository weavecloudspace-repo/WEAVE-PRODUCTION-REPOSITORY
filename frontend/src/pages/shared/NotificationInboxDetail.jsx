import { useEffect, useEffectEvent, useState } from "react";
import { Link } from "react-router-dom";

import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import { getErrorMessage } from "../../services/api";
import { notificationService } from "../../services/communicationService";
import { isNotificationId, notificationActionHref } from "../../utils/notificationDeepLink";

export default function NotificationInboxDetail({ id, onClose, onRead }) {
  const [detail, setDetail] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const notifyRead = useEffectEvent((item) => onRead(item));
  const valid = isNotificationId(id);
  const current = detail?.id === id ? detail : null;

  useEffect(() => {
    if (!valid) return undefined;
    const controller = new AbortController();
    const { signal } = controller;

    async function open() {
      let item;
      try {
        item = await notificationService.get(id, { signal });
        if (signal.aborted) return;
        if (item.status === "dismissed") {
          setDetail({ id, unavailable: true });
          return;
        }
        setDetail({ id, item });
      } catch (error) {
        if (!signal.aborted) {
          const unavailable = [403, 404, 422].includes(error?.status);
          setDetail({ id, unavailable, error: getErrorMessage(error, "Could not load this notification.") });
        }
        return;
      }

      if (item.status !== "unread") return;
      try {
        const read = await notificationService.markRead(id, { signal });
        if (!signal.aborted) notifyRead({ ...item, ...read, status: "read" });
      } catch {
        // The detail is still readable; leave the unread state unchanged.
      }
    }

    open();
    return () => controller.abort();
  }, [id, valid, attempt]);

  const item = current?.item;
  const action = notificationActionHref(item?.action_path);
  const unavailable = !valid || current?.unavailable;

  return (
    <Modal
      open
      placement="bottom"
      title={item?.title || "Notification"}
      description={item?.delivered_at ? new Date(item.delivered_at).toLocaleString() : undefined}
      onClose={onClose}
      className="sm:max-w-lg"
      footer={
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Close</Button>
          {action ? (
            <Link to={action} className="inline-flex min-h-11 items-center rounded-lg bg-primary px-4 text-sm font-semibold text-white hover:opacity-90 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
              Open related page
            </Link>
          ) : null}
        </div>
      }
    >
      {unavailable ? (
        <p className="text-sm text-text-muted">This notification is no longer available.</p>
      ) : current?.error ? (
        <div className="space-y-3">
          <p role="alert" className="text-sm text-error">{current.error}</p>
          <Button variant="outline" onClick={() => { setDetail(null); setAttempt((value) => value + 1); }}>
            Try again
          </Button>
        </div>
      ) : item ? (
        <p className="whitespace-pre-wrap break-words text-sm leading-6 text-text-muted">{item.preview || "There’s no additional information for this notification."}</p>
      ) : (
        <p role="status" className="text-sm text-text-muted">Opening notification…</p>
      )}
    </Modal>
  );
}
