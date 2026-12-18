import { useState } from 'react'
import { Table, ChevronDown, ChevronUp } from 'lucide-react'
import { Badge } from '../../components/common'

const DELIMITER_NAMES = { ',': 'comma', ';': 'semicolon' }

/**
 * Step 2 (FR-CSV-001): server preview. Shows the headers, detected delimiter, total row count and
 * up to 20 sample rows exactly as returned by `POST /datasets/preview`; `row_number` is the physical CSV line.
 */
export function HeaderPreviewCard({ headers = [], previewRows = [], rowCount = 0, delimiter = ',' }) {
  const [showAllRows, setShowAllRows] = useState(false)
  const displayRows = showAllRows ? previewRows : previewRows.slice(0, 5)

  return (
    <section
      data-tour="datasets-preview"
      aria-labelledby="csv-preview-title"
      className="rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5 space-y-6"
    >
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-carbon-700 pb-4">
        <div>
          <h2 id="csv-preview-title" className="text-xl font-semibold text-zinc-100">Step 2: Preview Headers & Sample Data</h2>
          <p className="text-sm text-zinc-400 mt-1">
            The server accepted the file structure. Review the columns and sample rows before mapping.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="info">{headers.length} Columns</Badge>
          <Badge variant="neutral">{rowCount} Rows</Badge>
          <Badge variant="neutral">Delimiter: {DELIMITER_NAMES[delimiter] ?? delimiter}</Badge>
        </div>
      </div>

      <div className="space-y-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
          Discovered Columns ({headers.length})
        </h3>
        <ul className="flex flex-wrap gap-2 pt-1">
          {headers.map((header, index) => (
            <li
              key={header}
              className="inline-flex items-center gap-1.5 rounded-lg border border-carbon-700 bg-carbon-900 px-3 py-1 text-xs font-mono text-zinc-200"
            >
              <span className="text-zinc-400 font-sans">#{index + 1}</span>
              <span className="font-semibold">{header}</span>
            </li>
          ))}
        </ul>
      </div>

      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400 flex items-center gap-1.5">
            <Table size={14} aria-hidden="true" />
            Sample Rows ({displayRows.length} of {rowCount})
          </h3>
          {previewRows.length > 5 && (
            <button
              type="button"
              aria-expanded={showAllRows}
              onClick={() => setShowAllRows(!showAllRows)}
              className="inline-flex items-center gap-1 text-xs text-zinc-200 hover:text-zinc-200"
            >
              {showAllRows ? <>Show fewer rows <ChevronUp size={14} aria-hidden="true" /></> : <>Show up to {previewRows.length} rows <ChevronDown size={14} aria-hidden="true" /></>}
            </button>
          )}
        </div>

        <div className="overflow-x-auto rounded-lg border border-carbon-700 bg-carbon-900">
          <table className="w-full text-left text-xs text-zinc-300">
            <caption className="sr-only">Sample CSV rows returned by the server preview</caption>
            <thead className="border-b border-carbon-700 bg-carbon-850 font-mono text-zinc-400">
              <tr>
                <th scope="col" className="px-3 py-2.5 w-12 text-zinc-400">Line</th>
                {headers.map((header) => (
                  <th key={header} scope="col" className="px-3 py-2.5 font-medium whitespace-nowrap">{header}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-carbon-700 font-mono">
              {displayRows.map((row) => (
                <tr key={row.row_number} className="hover:bg-carbon-850">
                  <td className="px-3 py-2 text-zinc-400">{row.row_number}</td>
                  {headers.map((header, cellIndex) => {
                    const value = row.values?.[cellIndex] ?? ''
                    const shown = value.length > 60 ? `${value.slice(0, 60)}…` : value
                    return (
                      <td key={header} className="px-3 py-2 whitespace-nowrap max-w-xs truncate" title={value}>
                        {value ? shown : <span className="text-zinc-400 italic">empty</span>}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  )
}
