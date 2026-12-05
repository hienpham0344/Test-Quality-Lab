const special = { '': 'project', '/workspace': 'overview', '/sources/new': 'sources' }

/**
 * Tour anchor for a sidebar link, derived from its path so new links get one automatically:
 * `/projects` -> `nav-projects`, `/projects/:id` -> `nav-project`, `/projects/:id/ai-config` -> `nav-ai-config`,
 * `/projects/:id/experiments/new` -> `nav-experiments-new`, `/projects/:id/evaluations` -> `nav-evaluations`.
 */
export function navTourId(to) {
  const path = String(to).replace(/^\/projects\/[^/]+/, '').replace(/\/+$/, '')
  return 'nav-' + (special[path] ?? path.slice(1).replaceAll('/', '-'))
}
