import { useQuery } from '@tanstack/react-query'
import { getReportProgress } from '../../services/api'

// Progress is the authoritative source of generation ordinals. Execution
// queue positions, when reported, are separate from these matrix ordinals.
export function useRunOrdinals(projectId, requestAuthed, enabled, paused = false) {
  const query = useQuery({
    queryKey: ['private', 'report-progress', projectId, null, null],
    queryFn: ({ signal }) => requestAuthed((token) => getReportProgress(token, projectId, {}, signal)),
    enabled, retry: false, gcTime: 0,
    refetchInterval: ({ state }) => paused || [401, 403, 404, 501].includes(state.error?.status) ? false : 5000,
    refetchOnWindowFocus: !paused,
    refetchOnReconnect: !paused,
    select: indexOrdinals,
  })
  return query.data
}

function indexOrdinals(progress) {
  return new Map(progress.runs.map((run) => [run.run_id, run.ordinal]))
}
