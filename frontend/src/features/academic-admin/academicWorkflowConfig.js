import {
  BarChart3,
  BookOpen,
  CalendarDays,
  FileText,
  Layers3,
  Pencil,
  Ruler,
  School,
  Users,
} from "lucide-react";

export const academicWorkflowOrder = [
  "sessions",
  "terms",
  "levels",
  "arm-labels",
  "classes",
  "departments",
  "subjects",
  "curriculum",
  "assignments",
  "school-calendar",
  "grading",
  "comment-templates",
  "results",
  "report-cards",
  "progression",
];

export const academicWorkflowConfig = {
  levels: {
    title: "Academic Levels",
    shortTitle: "Levels",
    description:
      "Define curriculum levels with institution-valid categories and progression positions.",
    icon: Layers3,
    tone: "primary",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "All Levels" },
      { id: "create", label: "Create Level" },
      { id: "draft", label: "Draft" },
      { id: "active", label: "Active" },
      { id: "inactive", label: "Inactive" },
      { id: "archived", label: "Archived" },
    ],
  },
  progression: {
    title: "Automatic Progression",
    shortTitle: "Progression",
    description:
      "Review level transitions and terminal levels before session closure.",
    icon: Layers3,
    tone: "success",
    defaultTab: "transitions",
    tabs: [{ id: "transitions", label: "Level Transitions" }],
  },
  "arm-labels": {
    title: "Arm Labels",
    shortTitle: "Arm Labels",
    description:
      "Manage reusable labels such as A, B and C. Labels do not carry academic meaning.",
    icon: School,
    tone: "accent",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "All Labels" },
      { id: "create", label: "Add Arm Label" },
      { id: "active", label: "Active" },
      { id: "inactive", label: "Inactive" },
      { id: "archived", label: "Archived" },
    ],
  },
  classes: {
    title: "Classes",
    shortTitle: "Classes",
    description:
      "Create concrete class arms from a level and arm label; specialization is configured per term.",
    icon: School,
    tone: "primary",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "Overview" },
      { id: "create", label: "Create Class" },
      { id: "active", label: "Active Classes" },
      { id: "inactive", label: "Inactive Classes" },
      { id: "archived", label: "Archived Classes" },
    ],
  },
  departments: {
    title: "Departments",
    shortTitle: "Departments",
    description:
      "Create school-wide specializations, choose which levels use them, and set term-specific class placement.",
    icon: Users,
    tone: "warning",
    defaultTab: "pool",
    tabs: [
      { id: "pool", label: "Department Pool" },
      { id: "availability", label: "Level Availability" },
      { id: "placements", label: "Class Placements" },
    ],
  },
  subjects: {
    title: "Subjects",
    shortTitle: "Subjects",
    description:
      "Manage the school-wide subject pool. Curriculum decides where each subject is taught.",
    icon: BookOpen,
    tone: "success",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "Overview" },
      { id: "create", label: "Create Subject" },
      { id: "active", label: "Active Subjects" },
      { id: "inactive", label: "Inactive Subjects" },
      { id: "archived", label: "Archived Subjects" },
    ],
  },
  curriculum: {
    title: "Curriculum",
    shortTitle: "Curriculum",
    description:
      "Attach subjects to academic levels. Subjects are compulsory unless explicitly marked elective.",
    icon: BookOpen,
    tone: "accent",
    defaultTab: "subjects",
    tabs: [
      { id: "subjects", label: "Curriculum Subjects" },
      { id: "applicability", label: "Subject Applicability" },
    ],
  },
  assignments: {
    title: "Teacher Assignments",
    shortTitle: "Assignments",
    description:
      "Review who teaches each class subject and manage the assignment lifecycle from one list.",
    icon: Users,
    tone: "warning",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "Assignments" },
      { id: "assign", label: "Assign Teacher" },
    ],
  },
  sessions: {
    title: "Academic Sessions",
    shortTitle: "Sessions",
    description:
      "Create school years, open the current year, and close a completed year with explicit readiness checks.",
    icon: CalendarDays,
    tone: "primary",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "Overview" },
      { id: "create", label: "Create Session" },
      { id: "draft", label: "Draft Sessions" },
      { id: "open", label: "Open Session" },
      { id: "closing", label: "Closing" },
      { id: "closed", label: "Closed Sessions" },
    ],
  },
  terms: {
    title: "Academic Terms",
    shortTitle: "Terms",
    description: "Create, edit, open and close academic terms.",
    icon: CalendarDays,
    tone: "success",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "Overview" },
      { id: "create", label: "Create Term" },
      { id: "draft", label: "Draft Terms" },
      { id: "open", label: "Open Term" },
      { id: "closing", label: "Closing" },
      { id: "closed", label: "Closed Terms" },
    ],
  },
  grading: {
    title: "Grading Configuration",
    shortTitle: "Grading",
    description:
      "Set assessment components and grading rules before processing results.",
    icon: Ruler,
    tone: "warning",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "Overview" },
      { id: "assessment-schemes", label: "Assessment Scheme" },
      { id: "create", label: "Create Rule" },
      { id: "active", label: "Active Rules" },
      { id: "inactive", label: "Inactive Rules" },
    ],
  },
  "comment-templates": {
    title: "Comment Templates",
    shortTitle: "Comment Templates",
    description:
      "Manage your personal principal-comment templates and grade defaults without changing historical report text.",
    icon: FileText,
    tone: "accent",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "All Templates" },
      { id: "active", label: "Active" },
      { id: "inactive", label: "Inactive" },
      { id: "archived", label: "Archived" },
    ],
  },
  results: {
    title: "Results Management",
    shortTitle: "Results",
    description:
      "Find result records quickly, filter by academic context, and run lifecycle actions from each row.",
    icon: Pencil,
    tone: "accent",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "Results" },
      { id: "broadsheet", label: "Student Broadsheet", to: "/admin/academic/results/broadsheet" },
      { id: "entry", label: "Create Result" },
      { id: "bulk-actions", label: "Bulk Actions" },
    ],
  },
  "report-cards": {
    title: "Report Cards",
    shortTitle: "Reports",
    description:
      "Review, generate and publish report cards from one simplified records workspace.",
    icon: FileText,
    tone: "primary",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "Reports" },
      { id: "generate", label: "Generate Reports" },
      { id: "bulk-actions", label: "Bulk Actions" },
      { id: "override-audit", label: "Override Audit" },
    ],
  },
  "school-calendar": {
    title: "School Calendar",
    shortTitle: "Calendar",
    description:
      "Set school days, holidays, events and closures for the selected term.",
    icon: CalendarDays,
    tone: "success",
    defaultTab: "overview",
    tabs: [
      { id: "overview", label: "Overview" },
      { id: "setup", label: "Setup" },
      { id: "calendar", label: "Calendar" },
      { id: "events", label: "Events" },
      { id: "closures", label: "Closures" },
    ],
  },
};

export const academicToneStyles = {
  primary: "bg-primary-soft text-primary",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-amber-900",
  accent: "bg-accent-soft text-accent",
  neutral: "bg-surface-muted text-text-muted",
};

export const academicWorkflowSummaryCards = [
  { label: "Sessions", description: "School year lifecycle", to: "/admin/academic/sessions", icon: CalendarDays },
  { label: "Terms", description: "Term lifecycle and opening", to: "/admin/academic/terms", icon: CalendarDays },
  { label: "Levels", description: "Curriculum category and progression", to: "/admin/academic/levels", icon: Layers3 },
  { label: "Arm Labels", description: "Reusable class arm labels", to: "/admin/academic/arm-labels", icon: School },
  { label: "Classes", description: "Level + arm class groups", to: "/admin/academic/classes", icon: School },
  { label: "Departments", description: "Pool, level availability and placement", to: "/admin/academic/departments", icon: Users },
  { label: "Subjects", description: "School subject pool", to: "/admin/academic/subjects", icon: BookOpen },
  { label: "Curriculum", description: "Subjects taught at each level", to: "/admin/academic/curriculum", icon: BookOpen },
  { label: "Assignments", description: "Who teaches each class subject", to: "/admin/academic/assignments", icon: Users },
  { label: "Calendar", description: "Term days and school events", to: "/admin/academic/school-calendar", icon: CalendarDays },
  { label: "Grading", description: "Assessment and score rules", to: "/admin/academic/grading", icon: Ruler },
  { label: "Comment Templates", description: "Personal principal comment wording", to: "/admin/academic/comment-templates", icon: FileText },
  { label: "Results", description: "Scores and lifecycle", to: "/admin/academic/results", icon: BarChart3 },
  { label: "Reports", description: "Report card generation", to: "/admin/academic/report-cards", icon: FileText },
];
