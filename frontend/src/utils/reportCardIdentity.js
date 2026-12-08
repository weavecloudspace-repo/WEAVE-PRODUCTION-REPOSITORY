import { cleanText } from "./academicDashboard.js";
import { formatAssessmentCell } from "./assessmentMatrix.js";
import { formatNormalizedScore, formatScoreWithMaximum, reportCardMaximum } from "./scoreDisplay.js";

export function reportCardIdentity(card) {
  const field = (label, value) => ({ label, value: cleanText(value, "—") });
  return [
    [
      field("Student", card.student_name),
      field("Admission number", card.admission_number),
      field("Class", [card.class_name, card.class_arm].filter(Boolean).join(" ")),
      field("Department", card.department_name || "General"),
    ],
    [
      field("Average", formatNormalizedScore(card.average_score)),
      field("Total score", formatScoreWithMaximum(card.total_score, reportCardMaximum(card))),
      field("Class position", formatAssessmentCell({ score: card.position, maximum: card.position_out_of })),
      field("Class teacher", card.class_teacher_name),
    ],
  ];
}
