import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  isNotificationId,
  notificationActionHref,
  notificationInboxHref,
} from "../../src/utils/notificationDeepLink.js";

const id = "2483e4c1-c76b-420a-8f58-b25430bcc839";
const readSource = (path) => readFileSync(new URL(`../../src/${path}`, import.meta.url), "utf8");

test("notifications deep link to the role inbox and preserve unrelated parameters", () => {
  assert.equal(notificationInboxHref("/teacher/inbox?view=all", id), `/teacher/inbox?view=all&notification=${id}`);
  assert.equal(isNotificationId(id), true);
  assert.equal(isNotificationId("../notifications"), false);
});

test("notification details only offer safe same-origin app links", () => {
  assert.equal(notificationActionHref("/student/results?term=2"), "/student/results?term=2");
  for (const path of ["https://outside.example", "//outside.example", "/\\outside.example", "/\t/outside.example", "javascript:alert(1)"]) {
    assert.equal(notificationActionHref(path), null, path);
  }
});

test("the bell row navigates separately from delete and the inbox fetches the exact item", () => {
  const topbar = readSource("components/layout/Topbar.jsx");
  const inbox = readSource("pages/shared/CommunicationInboxPage.jsx");
  const detail = readSource("pages/shared/NotificationInboxDetail.jsx");
  assert.match(topbar, /to=\{notificationInboxHref\(notificationPath, item.id\)\}[\s\S]*?<\/Link>[\s\S]*?Delete notification/u);
  assert.match(inbox, /searchParams.get\(NOTIFICATION_QUERY_KEY\)/);
  assert.match(inbox, /next.delete\(NOTIFICATION_QUERY_KEY\)/);
  assert.match(detail, /notificationService.get\(id, \{ signal \}\)/);
  assert.match(detail, /if \(item.status !== "unread"\) return;/);
  assert.match(detail, /placement="bottom"/);
});
