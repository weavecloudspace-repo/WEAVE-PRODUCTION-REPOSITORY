import { useAcademicRealtime } from "../../hooks/useAcademicRealtime";
import { useAcademicRequestQueue } from "../../hooks/useAcademicRequestQueue";
import { useEffect, useRef, useState } from "react";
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
  const requestRef = useRef(null);

  const scopedCard = result?.key === requestKey ? result.card : null;
  const loadPreview = useAcademicRequestQueue(requestKey, async ({ controller, quiet }) => {
    if (!cardId || (role === "parent" && !childId)) return;
    requestRef.current = controller;
    const options = { signal: controller.signal };
    const loaders = {
      admin: () => reportCardService.getAdminReportCard(cardId, options),
      teacher: () => reportCardService.getTeacherReportCard(cardId, options),
      parent: () => reportCardService.getChildReportCard(childId, cardId, options),
      student: () => reportCardService.getMyReportCard(cardId, options),
    };
    const request = (loaders[role] || loaders.student)();

    await request.then((card) => {
      if (controller.signal.aborted) return;
      if (!card || (role !== "admin" && String(card.status).toLowerCase() !== "published")) {
        setResult({ key: requestKey, error: "This report card is not available." });
        return;
      }
      setResult({ key: requestKey, card });
    }).catch((error) => {
      if (!controller.signal.aborted && (!quiet || [401, 403, 404].includes(error?.response?.status ?? error?.status))) {
        setResult({ key: requestKey, error: getErrorMessage(error, "Could not load report card.") });
      }
    });
  });
  useEffect(() => { void loadPreview(); }, [loadPreview]);
  useAcademicRealtime({
    enabled: Boolean(cardId && ["admin", "teacher"].includes(role)),
    domains: ["report_cards"],
    classId: scopedCard?.class_id,
    termId: scopedCard?.academic_term_id,
    studentId: scopedCard?.student_id,
  }, () => void loadPreview({ quiet: true }));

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
    if (card?.id === cardId) {
      requestRef.current?.abort();
      setResult({ key: requestKey, card });
    }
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
    refresh: () => loadPreview({ quiet: true, priority: true }),
  };
}
