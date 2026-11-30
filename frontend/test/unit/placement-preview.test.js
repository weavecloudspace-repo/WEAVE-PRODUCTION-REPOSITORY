import assert from "node:assert/strict";
import test from "node:test";
import { buildPlacementSubjectGroups, resultImpactLabel } from "../../src/components/students/placementPreview.js";

const subject = (id, name) => ({ curriculum_subject_id: id, subject_name: name });

test("applicable subjects show a source and destination with no duplicate unscored row", () => {
  const english = subject("english", "English");
  const math = subject("math", "Mathematics");
  const groups = buildPlacementSubjectGroups({
    subjects_remaining_applicable: [english, math],
    destination_subjects_without_scores: [math],
  });
  assert.deepEqual(groups.map((group) => group.id), ["applicable"]);
  assert.deepEqual(groups[0].rows, [
    { id: "english", source: "English", destination: "English", status: "Applicable" },
    { id: "math", source: "Mathematics", destination: "Mathematics", status: "No score yet" },
  ]);
});

test("same-name subjects with different curriculum identities are never falsely mapped", () => {
  const groups = buildPlacementSubjectGroups({
    subjects_becoming_historical_only: [subject("old-english", "English")],
    destination_subjects_without_scores: [subject("new-english", "English")],
  });
  assert.deepEqual(groups.map((group) => group.id), ["historical", "unscored"]);
  assert.equal(groups[0].rows[0].destination, "Historical record");
  assert.equal(groups[1].rows[0].source, "—");
  assert.equal(groups[1].rows[0].destination, "English");
});

test("empty subject groups are omitted and result actions retain their meanings", () => {
  assert.deepEqual(buildPlacementSubjectGroups({}), []);
  assert.equal(resultImpactLabel("automatic"), "Carry forward automatically");
  assert.equal(resultImpactLabel("requires_confirmation"), "Admin confirmation required");
  assert.equal(resultImpactLabel("historical_only"), "Preserve as historical");
  assert.equal(resultImpactLabel("unknown"), "Review required");
});
