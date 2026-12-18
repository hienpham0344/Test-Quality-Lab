import { ListSkeleton } from '../../components/common/ListSkeleton'
import { useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { FileSpreadsheet, PlusCircle, Database, ChevronRight, RefreshCw } from 'lucide-react'
import { CsvUploadCard } from './CsvUploadCard'
import { HeaderPreviewCard } from './HeaderPreviewCard'
import { ColumnMappingCard } from './ColumnMappingCard'
import { DatasetImportCard } from './DatasetImportCard'
import { DatasetResultsView } from './DatasetResultsView'
import { validateMapping } from './column-mapping'
import { describeDatasetError, mappingFieldErrors } from './dataset-errors'
import { useCsvImport } from './use-csv-import'
import { listDatasets, getDataset, AuthApiError, withSessionRefresh } from '../../services/api'
import { Badge } from '../../components/common'
import { formatDate } from '../../lib/format-date'

export function DatasetsManager({ session, projectId, onExpire, onRefresh }) {
  const queryClient = useQueryClient()
  const loadingDatasetRef = useRef(false)

  // Navigation mode: 'wizard' (new upload) | 'details' (inspecting a dataset) | 'list'
  const [viewMode, setViewMode] = useState('wizard')
  const [activeDatasetVersion, setActiveDatasetVersion] = useState(null)
  const [openError, setOpenError] = useState(null)

  // Wizard state: upload -> server preview -> mapping -> server import
  const csv = useCsvImport({ session, projectId, onExpire, onRefresh, onImported: handleDatasetCreated })

  async function requestAuthed(call) {
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    try {
      return await withSessionRefresh(session, refreshSession, call)
    } catch (error) {
      if (error instanceof AuthApiError && error.status === 401) {
        onExpire?.(attemptedSession)
      }
      throw error
    }
  }

  // Fetch list of datasets for this project
  const datasetsQuery = useQuery({
    queryKey: ['private', 'datasets', projectId],
    queryFn: ({ signal }) => requestAuthed((token) => listDatasets(token, projectId, signal)),
    enabled: Boolean(projectId && session?.accessToken),
    retry: false,
    gcTime: 0,
  })
  const expired = datasetsQuery.error instanceof AuthApiError && datasetsQuery.error.status === 401

  // When dataset is created via backend
  function handleDatasetCreated(versionOutput) {
    setActiveDatasetVersion(versionOutput)
    setViewMode('details')
    void queryClient.invalidateQueries({ queryKey: ['private', 'datasets', projectId] })
  }

  // When inspecting an existing dataset from list
  async function handleSelectExistingDataset(datasetId) {
    if (loadingDatasetRef.current) return
    loadingDatasetRef.current = true
    setOpenError(null)
    try {
      const details = await requestAuthed((token) => getDataset(token, projectId, datasetId))
      setActiveDatasetVersion(details)
      setViewMode('details')
    } catch (err) {
      if (err instanceof AuthApiError && err.status === 401) {
        return
      }
      setOpenError(describeDatasetError(err).message)
    } finally {
      loadingDatasetRef.current = false
    }
  }

  function handleStartNewUpload() {
    csv.reset()
    setActiveDatasetVersion(null)
    setViewMode('wizard')
  }

  const existingDatasets = datasetsQuery.data || []

  return (
    <div className="space-y-6">
      {/* Top action / view switcher bar */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-carbon-700 pb-4">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleStartNewUpload}
            className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
              viewMode === 'wizard'
                ? 'bg-zinc-100 text-zinc-950'
                : 'bg-carbon-800 text-zinc-300 hover:bg-carbon-700'
            }`}
          >
            <PlusCircle size={15} />
            Import CSV Dataset
          </button>
          <button
            type="button"
            onClick={() => setViewMode('list')}
            className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-medium transition ${
              viewMode === 'list'
                ? 'bg-zinc-100 text-zinc-950'
                : 'bg-carbon-800 text-zinc-300 hover:bg-carbon-700'
            }`}
          >
            <Database size={15} />
            Project Datasets ({existingDatasets.length})
          </button>
        </div>

        {viewMode === 'details' && activeDatasetVersion && (
          <div className="flex items-center gap-2 text-xs text-zinc-400">
            <span>Viewing Dataset:</span>
            <span className="font-mono text-zinc-200">{activeDatasetVersion.dataset_id.slice(0, 8)}…</span>
            <Badge variant="info">Rev {activeDatasetVersion.revision}</Badge>
          </div>
        )}
      </div>

      {/* VIEW 1: Datasets List */}
      {viewMode === 'list' && (
        <section data-tour="datasets-list" aria-labelledby="datasets-list-title" className="rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5 space-y-6">
          <div className="flex items-center justify-between border-b border-carbon-700 pb-4">
            <div>
              <h2 id="datasets-list-title" className="text-xl font-semibold text-zinc-100">Project Datasets</h2>
              <p className="text-sm text-zinc-400 mt-0.5">
                Saved test case datasets and immutable selection snapshots for this project.
              </p>
            </div>
            <button
              type="button"
              onClick={() => { void datasetsQuery.refetch() }}
              disabled={datasetsQuery.isFetching}
              className="inline-flex items-center gap-1.5 rounded-lg border border-carbon-700 px-3 py-1.5 text-xs text-zinc-300 hover:bg-carbon-800"
            >
              <RefreshCw size={13} className={datasetsQuery.isFetching ? 'animate-spin' : ''} />
              Refresh
            </button>
          </div>

          {(datasetsQuery.isPending || expired) && (
            <ListSkeleton label="Loading project datasets…" />
          )}

          {datasetsQuery.isError && !expired && (
            <p role="alert" className="text-sm text-red-300 bg-red-950/40 p-4 rounded-lg border border-red-800">
              Failed to load datasets. {describeDatasetError(datasetsQuery.error).message}
            </p>
          )}

          {openError && (
            <p role="alert" className="text-sm text-red-300 bg-red-950/40 p-4 rounded-lg border border-red-800">
              Could not open the dataset. {openError}
            </p>
          )}

          {!datasetsQuery.isPending && !datasetsQuery.isError && existingDatasets.length === 0 && (
            <div className="text-center py-12 space-y-3">
              <div className="p-3 rounded-full bg-carbon-800 text-zinc-400 w-12 h-12 mx-auto flex items-center justify-center">
                <FileSpreadsheet size={24} />
              </div>
              <h3 className="text-base font-medium text-zinc-100">No datasets uploaded yet</h3>
              <p className="text-xs text-zinc-400 max-w-sm mx-auto">
                Upload a CSV benchmark or problem suite to preview headers, configure column mapping, and validate test cases.
              </p>
              <button
                type="button"
                onClick={handleStartNewUpload}
                className="inline-flex items-center gap-2 rounded-lg bg-zinc-100 px-4 py-2 text-xs font-medium text-zinc-950 hover:bg-white"
              >
                <PlusCircle size={15} />
                Upload first dataset
              </button>
            </div>
          )}

          {existingDatasets.length > 0 && (
            <div className="divide-y divide-carbon-700 border border-carbon-700 rounded-lg overflow-hidden">
              {existingDatasets.map((ds) => (
                <div
                  key={ds.id}
                  className="flex flex-col sm:flex-row sm:items-center sm:justify-between p-4 bg-carbon-900 hover:bg-carbon-850 transition gap-3"
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <FileSpreadsheet size={16} className="text-zinc-300 shrink-0" />
                      <span className="font-mono text-sm font-semibold text-zinc-100">
                        {ds.id}
                      </span>
                      <Badge variant="neutral" className="font-mono">Revision {ds.current_revision}</Badge>
                    </div>
                    <p className="font-mono text-xs tabular-nums text-zinc-400">
                      Created {formatDate(ds.created_at)} · Updated {formatDate(ds.updated_at)}
                      {ds.original_sha256 ? ` · Original SHA-256: ${ds.original_sha256.slice(0, 12)}` : ''}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleSelectExistingDataset(ds.id)}
                    className="inline-flex items-center gap-1.5 self-start sm:self-auto rounded-lg border border-carbon-700 bg-carbon-850 px-3.5 py-1.5 text-xs font-medium text-zinc-200 hover:bg-carbon-800 hover:text-white"
                  >
                    View & Select Rows
                    <ChevronRight size={14} />
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* VIEW 2: Dataset Results & Row Selection Details */}
      {viewMode === 'details' && activeDatasetVersion && (
        <DatasetResultsView
          dataset={activeDatasetVersion}
          projectId={projectId}
          session={session}
          onExpire={onExpire}
          onRefresh={onRefresh}
          onNewUpload={handleStartNewUpload}
          onDatasetUpdated={(updated) => setActiveDatasetVersion(updated)}
        />
      )}

      {/* VIEW 3: CSV upload -> server preview -> column mapping -> server import */}
      {viewMode === 'wizard' && (
        <div className="space-y-8">
          <CsvUploadCard
            file={csv.file}
            delimiter={csv.delimiter}
            onDelimiterChange={csv.setDelimiter}
            onSelectFile={csv.selectFile}
            onClear={csv.reset}
            onRetry={csv.retryPreview}
            previewing={csv.previewing}
            previewError={csv.previewError}
            rowCount={csv.preview?.row_count ?? null}
          />

          {csv.preview && (
            <>
              <HeaderPreviewCard
                headers={csv.preview.headers}
                previewRows={csv.preview.preview_rows}
                rowCount={csv.preview.row_count}
                delimiter={csv.preview.delimiter}
              />
              <ColumnMappingCard
                headers={csv.preview.headers}
                sampleRow={csv.preview.preview_rows?.[0]?.values ?? []}
                mapping={csv.mapping}
                onMappingChange={csv.changeMapping}
                serverErrors={mappingFieldErrors(csv.importError?.fields)}
              />
              <DatasetImportCard
                rowCount={csv.preview.row_count}
                canImport={validateMapping(csv.mapping, csv.preview.headers).isValid}
                importing={csv.importing}
                importError={csv.importError}
                onImport={() => { void csv.runImport() }}
              />
            </>
          )}
        </div>
      )}
    </div>
  )
}
