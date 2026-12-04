const normalize = (value) => String(value ?? "").trim().toLowerCase().replace(/\s+/g, " ");

export function buildAssessmentMatrix(lines, getComponents = (row) => row.components || []) {
  const byKey = new Map();
  const componentsByLine = lines.map((line) => getComponents(line));
  const codeById = new Map();
  for (const components of componentsByLine) {
    for (const component of components) {
      const id = component.assessment_component_id || component.component_id || component.id;
      const code = normalize(component.code || component.component_code);
      if (id && code && !codeById.has(id)) codeById.set(id, code);
    }
  }
  const indexedRows = lines.map((line, lineIndex) => {
    const byColumn = new Map();
    componentsByLine[lineIndex].forEach((component, index) => {
      const label = component.name || component.component_name || component.code || "Assessment";
      const id = component.assessment_component_id || component.component_id || component.id;
      const code = normalize(component.code || component.component_code);
      const canonicalCode = codeById.get(id) || code;
      const base = canonicalCode ? `code:${canonicalCode}` : id ? `id:${id}` : `label:${normalize(label)}`;
      // Keep separately recorded components even if a legacy row repeats a code or label.
      let key = byColumn.has(base) ? `${base}#${id || index}` : base;
      while (byColumn.has(key)) key += `#${index}`;
      const position = component.position == null || component.position === ""
        ? Number.POSITIVE_INFINITY
        : Number(component.position);
      const existing = byKey.get(key);
      if (!existing) byKey.set(key, { key, label, position: Number.isFinite(position) ? position : Infinity });
      else if (Number.isFinite(position) && position < existing.position) existing.position = position;
      byColumn.set(key, {
        score: component.score ?? null,
        maximum: component.maximum_score ?? component.maximum ?? component.max_score ?? null,
        component,
      });
    });
    return { line, byColumn };
  });
  // Stable sort retains discovery order when the API did not send a position.
  const columns = [...byKey.values()]
    .sort((a, b) => a.position - b.position)
    .map(({ key, label }) => ({ key, label }));
  return {
    columns,
    rows: indexedRows.map(({ line, byColumn }) => ({ line, cells: columns.map(({ key }) => byColumn.get(key) ?? null) })),
  };
}

export function formatAssessmentCell(cell) {
  if (cell?.score == null || cell.score === "") return "—";
  return cell.maximum == null || cell.maximum === ""
    ? String(cell.score)
    : `${cell.score}/${cell.maximum}`;
}

// Keep printed columns readable even when a school defines many assessment components.
export const ASSESSMENT_PRINT_COLUMNS = 5;

export function assessmentColumnGroups(matrix, size = ASSESSMENT_PRINT_COLUMNS) {
  if (matrix.columns.length <= size) return [matrix];
  return Array.from({ length: Math.ceil(matrix.columns.length / size) }, (_, i) => {
    const start = i * size;
    return {
      columns: matrix.columns.slice(start, start + size),
      rows: matrix.rows.map(({ line, cells }) => ({ line, cells: cells.slice(start, start + size) })),
    };
  });
}
