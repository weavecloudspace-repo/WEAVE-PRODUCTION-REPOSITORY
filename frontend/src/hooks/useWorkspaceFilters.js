import { useState } from "react";
import { authSession } from "../services/api";
import { getTokenPayload } from "../utils/auth";
import { readWorkspaceFilters, saveWorkspaceFilters, workspaceFilterKey } from "../utils/workspaceFilters";

const storage = () => window.sessionStorage;
const currentKey = (page) => {
  try {
    return workspaceFilterKey(page, getTokenPayload(authSession.getToken()));
  } catch {
    return "";
  }
};

// Captured from the authenticated dashboard mount. Writes from a previous
// principal are ignored after a school/account switch. Never persist form data.
export function useWorkspaceFilters(page) {
  const [{ key, saved }] = useState(() => {
    const key = currentKey(page);
    return { key, saved: readWorkspaceFilters(storage, key) };
  });
  const remember = (patch) => {
    if (key && key === currentKey(page)) saveWorkspaceFilters(storage, key, patch);
  };
  return { saved, remember };
}
