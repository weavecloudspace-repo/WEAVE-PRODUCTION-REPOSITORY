import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import * as React from "react";
import { transformWithOxc } from "vite";
import { cleanText } from "../../src/utils/academicDashboard.js";
import { formatAssessmentCell } from "../../src/utils/assessmentMatrix.js";
import { hybridCbtState } from "../../src/utils/hybridCbtState.js";
import {
  displayStatusLabel,
  hasValue,
  scoreDisplayValue,
  statusVariant,
} from "../../src/pages/student/studentPageUtils.js";

// Exercise real handlers and JSX without a DOM dependency. Hook state is retained between renders.
async function loadComponent(path, name, bindings) {
  const source = (await readFile(new URL(path, import.meta.url), "utf8"))
    .trimStart()
    .replace(/^import[\s\S]*?;\s*/gm, "")
    .replace(/export default function /, "function ")
    .replace(/export default \w+;/, "");
  const { code } = await transformWithOxc(source, `${name}.jsx`, {
    jsx: { runtime: "classic" },
  });
  return new Function(...Object.keys(bindings), `${code}\nreturn ${name};`)(
    ...Object.values(bindings),
  );
}

function elements(node) {
  if (!node || typeof node !== "object") return [];
  if (Array.isArray(node)) return node.flatMap(elements);
  if (typeof node.type === "function") return elements(node.type(node.props));
  return [node, ...elements(node.props?.children)];
}

const icon = () => null;
const cardComponent = await loadComponent(
  "../../src/components/student/StudentSubjectPerformanceCard.jsx",
  "StudentSubjectPerformanceCard",
  {
    React,
    ArrowUpRight: icon,
    BookOpen: icon,
    UserRound: icon,
    Link: "a",
    Badge: "span",
    Card: "article",
    cleanText,
    displayStatusLabel,
    hasValue,
    scoreDisplayValue,
    statusVariant,
    cn: (...values) => values.filter(Boolean).join(" "),
  },
);
const ring = (score, maximum) =>
  elements(
    cardComponent({
      card: { id: "subject", total_score: score, maximum_score: maximum },
    }),
  ).find((node) => ["meter", "img"].includes(node.props.role));

test("score ring uses total divided by the configured maximum, including decimal marks", () => {
  const meter = ring("37.5", "50");
  assert.equal(meter.props["aria-valuenow"], 37.5);
  assert.equal(meter.props["aria-valuemax"], 50);
  assert.match(meter.props.style.background, /270deg/);
});

test("missing marks and a recorded zero have distinct accessible states", () => {
  assert.equal(ring(null, 100).props.role, "img");
  assert.match(ring(null, 100).props["aria-label"], /awaiting marks/);
  assert.equal(ring(0, 100).props.role, "meter");
  assert.equal(ring(0, 100).props["aria-valuenow"], 0);
});

test("ring handles missing limits and clamps visual fill to its range", () => {
  assert.equal(ring(10, 0).props.role, "img");
  assert.equal(ring(10, null).props.role, "img");
  assert.match(ring(120, 100).props.style.background, /360deg/);
  assert.match(ring(-2, 100).props.style.background, /0deg/);
});

test("draft subject cards show recorded components without releasing official totals", () => {
  const card = {
    id: "subject",
    subject_name: "Mathematics",
    status: "in_progress",
    total_score: null,
    maximum_score: 100,
    grade: null,
    components: [{
      assessment_component_id: "exam",
      name: "CBT Exam",
      score: "0",
      maximum_score: "60",
    }],
  };
  const nodes = elements(cardComponent({ card }));
  assert.equal(ring(null, 100).props.role, "img");
  const contents = nodes.map((node) => JSON.stringify(node.props?.children ?? "")).join(" ");
  assert.match(contents, /In progress/);
  assert.match(contents, /CBT Exam/);
  assert.doesNotMatch(contents, /Awaiting marks/);
});

test("subject cards show all recorded marks except incomplete hybrid components", () => {
  const component = (name, score, options = {}) => ({
    assessment_component_id: name,
    name,
    score,
    maximum_score: 20,
    ...options,
  });
  const card = {
    id: "subject",
    status: "in_progress",
    total_score: null,
    maximum_score: 100,
    components: [
      component("CA 1", 0),
      component("CA 2", 12),
      component("CA 3", 16),
      component("CBT pending", 8, { is_hybrid: true, is_complete: false, theory_score: 8 }),
      component("Theory pending", 10, { is_hybrid: true, is_complete: false, cbt_score: 10 }),
      component("Hybrid exam", 18, { is_hybrid: true, is_complete: true, cbt_score: 10, theory_score: 8 }),
      component("Fully CBT exam", 14, { is_hybrid: true, is_complete: true, cbt_score: 14, cbt_maximum_score: 20 }),
      component("No score", null),
    ],
  };
  const nodes = elements(cardComponent({ card }));
  const rows = nodes.filter((node) => node.type === "p" && node.key !== null);
  assert.deepEqual(rows.map((node) => node.props.children.join("")), [
    "CA 1: 0 / 20",
    "CA 2: 12 / 20",
    "CA 3: 16 / 20",
    "Hybrid exam: 18 / 20",
    "Fully CBT exam: 14 / 20",
  ]);
  assert.ok(nodes.some((node) => node.props["aria-label"] === "Total score: awaiting marks"));
  assert.equal(nodes.some((node) => node.props.role === "meter"), false);
});

test("subject details show theory only for exams with theory marks allocated", async () => {
  const renderAssessment = await loadComponent(
    "../../src/pages/student/StudentSubjectDetailsPage.jsx",
    "renderStudentAssessment",
    { React, hasValue, formatAssessmentCell, hybridCbtState },
  );
  const labels = (cell) => elements(renderAssessment(cell))
    .filter((node) => node.type === "span")
    .map((node) => [node.props.children].flat().join(""));
  const split = {
    score: 15,
    maximum: 60,
    component: {
      is_hybrid: true,
      is_complete: false,
      cbt_score: 15,
      cbt_maximum_score: 30,
      theory_score: null,
      theory_maximum_score: 30,
    },
  };
  assert.deepEqual(labels(split), ["15/60", "CBT: 15/30", "Theory: Awaiting marks"]);
  assert.deepEqual(labels({
    ...split,
    component: { ...split.component, is_complete: true, theory_score: 0 },
  }), ["15/60", "25.0%", "CBT: 15/30", "Theory: 0/30"]);

  const full = {
    score: "40.00",
    maximum: "70.00",
    component: {
      ...split.component,
      is_complete: true,
      cbt_score: "40.00",
      cbt_maximum_score: "70.00",
      theory_maximum_score: "0.00",
    },
  };
  assert.deepEqual(labels(full), ["40.00/70.00", "57.1%", "CBT: 40.00/70.00"]);
  assert.equal(labels({
    ...full,
    component: { ...full.component, theory_maximum_score: null },
  }).some((label) => label.startsWith("Theory:")), false);
});

async function panelHarness(workspace, onSave) {
  const state = [];
  let cursor = 0;
  let status;
  const Panel = await loadComponent(
    "../../src/components/student/StudentElectiveSelectionPanel.jsx",
    "StudentElectiveSelectionPanel",
    {
      React,
      Check: icon,
      CheckCircle2: icon,
      LockKeyhole: icon,
      Button: "button",
      useMemo: (calculate) => calculate(),
      useEffect: (effect) => effect(),
      useState: (initial) => {
        const index = cursor++;
        if (!(index in state))
          state[index] = typeof initial === "function" ? initial() : initial;
        return [
          state[index],
          (next) => {
            state[index] =
              typeof next === "function" ? next(state[index]) : next;
          },
        ];
      },
    },
  );
  const render = (nextWorkspace = workspace) => {
    workspace = nextWorkspace;
    cursor = 0;
    return elements(
      Panel({
        workspace,
        onSave,
        onStateChange: (next) => {
          status = next;
        },
      }),
    );
  };
  return { render, status: () => status };
}

const group = (id, selected = [], options = {}) => ({
  elective_group_id: id,
  name: id,
  minimum_choices: 1,
  maximum_choices: 2,
  locked: false,
  subjects: [1, 2, 3].map((number) => ({
    curriculum_subject_id: `${id}${number}`,
    subject_name: `${id}${number}`,
    selected: selected.includes(number),
  })),
  ...options,
});
const option = (tree, name) =>
  tree.find(
    (node) =>
      node.type === "button" &&
      elements(node.props.children).some(
        (child) => child.props?.children === name,
      ),
  );
const save = (tree, name) =>
  tree.find((node) => node.props["aria-label"] === `Save choices for ${name}`);

test("saving one elective group preserves another group's unsaved choices", async () => {
  const workspace = { groups: [group("a"), group("b", [1])] };
  const updated = { groups: [group("a", [1]), group("b", [1])] };
  const writes = [];
  const panel = await panelHarness(workspace, async (...args) => {
    writes.push(args);
    return updated;
  });
  option(panel.render(), "b2").props.onClick();
  option(panel.render(), "a1").props.onClick();
  await save(panel.render(), "a").props.onClick();
  const refreshed = panel.render(updated);
  assert.deepEqual(writes, [["a", ["a1"]]]);
  assert.equal(option(refreshed, "b2").props["aria-pressed"], true);
  assert.equal(panel.status().dirty, true);
  assert.equal(save(refreshed, "a").props.disabled, true);
});

test("elective minimum, maximum and locked groups prevent invalid changes", async () => {
  let writes = 0;
  const panel = await panelHarness(
    { groups: [group("a", [1, 2]), group("b", [1], { locked: true })] },
    async () => {
      writes++;
    },
  );
  assert.equal(option(panel.render(), "a3").props.disabled, true);
  option(panel.render(), "a3").props.onClick();
  assert.equal(option(panel.render(), "a3").props["aria-pressed"], false);
  option(panel.render(), "b2").props.onClick();
  assert.equal(option(panel.render(), "b2").props["aria-pressed"], false);
  assert.equal(save(panel.render(), "b"), undefined);
  option(panel.render(), "a1").props.onClick();
  option(panel.render(), "a2").props.onClick();
  await save(panel.render(), "a").props.onClick();
  assert.equal(writes, 0);
  assert.ok(panel.render().some((node) => node.props.role === "alert"));
});

test("failed elective saves retain drafts and expose a retryable error", async () => {
  const panel = await panelHarness({ groups: [group("a", [1])] }, async () => {
    throw new Error("School choices changed; try again.");
  });
  option(panel.render(), "a2").props.onClick();
  await save(panel.render(), "a").props.onClick();
  const tree = panel.render();
  assert.equal(option(tree, "a2").props["aria-pressed"], true);
  assert.equal(save(tree, "a").props.disabled, false);
  assert.equal(panel.status().saving, false);
  assert.ok(
    tree.some(
      (node) =>
        node.props.role === "alert" &&
        node.props.children.includes("try again"),
    ),
  );
});
