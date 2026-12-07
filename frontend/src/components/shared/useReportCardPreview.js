import { useEffect, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { getErrorMessage } from "../../services/api";
import { reportCardService } from "../../services/reportCardService";
import { reportCardPreviewParams } from "./reportCardPreviewParams.js";

const fromListKey = "weaveReportPreviewFromList";

export default function useReportCardPreview(role, { enabled = true } = {}) {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const cardId = enabled ? params.get("preview") : null;
  const childId = role === "parent" ? params.get("preview_child") : null;
  const requestKey = cardId ? JSON.stringify([role, cardId, childId]) : "";
  const [result, setResult] = useState(null);

  useEffect(() => {
    if (!cardId || (role === "parent" && !childId)) return undefined;
    const controller = new AbortController();
    const options = { signal: controller.signal };
    const loaders = {
      admin: () => reportCardService.getAdminReportCard(cardId, options),
      teacher: () => reportCardService.getTeacherReportCard(cardId, options),
      parent: () => reportCardService.getChildReportCard(childId, cardId, options),
      student: () => reportCardService.getMyReportCard(cardId, options),
    };
    const request = (loaders[role] || loaders.student)();

    request.then((card) => {
      if (controller.signal.aborted) return;
      if (!card || (role !== "admin" && String(card.status).toLowerCase() !== "published")) {
        setResult({ key: requestKey, error: "This report card is not available." });
        return;
      }
      setResult({ key: requestKey, card });
    }).catch((error) => {
      if (!controller.signal.aborted) {
        setResult({ key: requestKey, error: getErrorMessage(error, "Could not load report card.") });
      }
    });
    return () => controller.abort();
  }, [cardId, childId, requestKey, role]);

  const current = result?.key === requestKey ? result : null;
  const missingChild = Boolean(cardId && role === "parent" && !childId);

  const open = (nextCardId, nextChildId) => {
    setResult(null);
    setParams(reportCardPreviewParams(params, nextCardId, nextChildId), {
      state: { ...location.state, [fromListKey]: location.pathname },
    });
  };
  const close = () => {
    setResult(null);
    if (location.state?.[fromListKey] === location.pathname) {
      navigate(-1);
    } else {
      setParams(reportCardPreviewParams(params), { replace: true });
    }
  };
  const updateCard = (card) => {
    if (card?.id === cardId) setResult({ key: requestKey, card });
  };

  return {
    cardId,
    childId,
    card: current?.card,
    error: missingChild ? "Choose a linked child from Report Cards before opening this report." : current?.error,
    loading: Boolean(cardId && !missingChild && !current),
    open,
    close,
    updateCard,
  };
}
