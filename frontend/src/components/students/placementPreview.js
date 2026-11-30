// The backend classifies subjects by curriculum identity, not display name.
export function buildPlacementSubjectGroups(preview) {
  const applicable = preview.subjects_remaining_applicable || [];
  const historical = preview.subjects_becoming_historical_only || [];
  const unscored = preview.destination_subjects_without_scores || [];
  const applicableIds = new Set(applicable.map((subject) => subject.curriculum_subject_id));
  const unscoredIds = new Set(unscored.map((subject) => subject.curriculum_subject_id));

  return [
    {
      id: "applicable",
      label: "Remain applicable",
      rows: applicable.map((subject) => ({
        id: subject.curriculum_subject_id,
        source: subject.subject_name,
        destination: subject.subject_name,
        status: unscoredIds.has(subject.curriculum_subject_id) ? "No score yet" : "Applicable",
      })),
    },
    {
      id: "historical",
      label: "Historical only",
      rows: historical.map((subject) => ({
        id: subject.curriculum_subject_id,
        source: subject.subject_name,
        destination: "Historical record",
        status: "Historical only",
      })),
    },
    {
      id: "unscored",
      label: "Destination subjects without scores",
      rows: unscored
        .filter((subject) => !applicableIds.has(subject.curriculum_subject_id))
        .map((subject) => ({
          id: subject.curriculum_subject_id,
          source: "—",
          destination: subject.subject_name,
          status: "No score yet",
        })),
    },
  ].filter((group) => group.rows.length > 0);
}

export function resultImpactLabel(action) {
  switch (action) {
    case "automatic": return "Carry forward automatically";
    case "requires_confirmation": return "Admin confirmation required";
    case "historical_only": return "Preserve as historical";
    default: return "Review required";
  }
}
