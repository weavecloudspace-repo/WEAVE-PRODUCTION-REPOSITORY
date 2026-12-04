import { buildAssessmentMatrix, formatAssessmentCell } from "../../utils/assessmentMatrix";

export default function AssessmentResultTable({
  lines,
  caption,
  rowLabel = "Subject",
  identify = (line) => line.id || line.result_id,
  subject = (line) => line.subject_name || "Subject",
  renderCell = formatAssessmentCell,
  trailingColumns = [],
}) {
  const { columns, rows } = buildAssessmentMatrix(lines);

  return (
    <div
      className="max-w-full overflow-x-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary"
      tabIndex={0}
      role="region"
      aria-label={caption}
    >
      <table className="w-full min-w-max divide-y divide-border text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-surface-muted/40 text-xs text-text-muted">
          <tr>
            <th scope="col" className="min-w-36 px-4 py-3 font-semibold">{rowLabel}</th>
            {columns.map(({ key, label }) => (
              <th key={key} scope="col" className="min-w-24 max-w-44 break-words px-4 py-3 text-right font-semibold">
                {label}
              </th>
            ))}
            {trailingColumns.map(({ label }) => (
              <th key={label} scope="col" className="min-w-24 px-4 py-3 text-right font-semibold">{label}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border/70">
          {rows.map(({ line, cells }, index) => (
            <tr key={identify(line) || index} className="align-top">
              <th scope="row" className="min-w-36 max-w-64 whitespace-normal break-words px-4 py-3 font-semibold text-text">
                {subject(line)}
              </th>
              {cells.map((cell, columnIndex) => (
                <td key={columns[columnIndex].key} className="px-4 py-3 text-right tabular-nums text-text">
                  {cell ? renderCell(cell) : <span aria-label="Not recorded">—</span>}
                </td>
              ))}
              {trailingColumns.map(({ label, render }) => (
                <td key={label} className="px-4 py-3 text-right tabular-nums text-text">{render(line)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
