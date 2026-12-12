import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  createDataset,
  createProject,
  cancelExecution,
  downloadStrategyComparisonCsv,
  getAssertionReviews,
  getDataset,
  getDatasetVersion,
  getExecution,
  getProject,
  getProjectHistory,
  getRunEvaluation,
  getStrategySummary,
  linkDatasetReference,
  listDatasets,
  listExecutions,
  listProjects,
  selectDatasetRows,
  triggerExecution,
  updateProject,
  upsertAssertionReviews,
  getCurrentUser,
  getHealth,
  login,
  logout,
  refreshSession,
  registerAccount,
  requestVerificationEmail,
  resetPassword,
  verifyEmail,
} from './api'

afterEach(() => vi.unstubAllGlobals())

function stubFetch(status = 200, body = { status: 'ok' }) {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status }))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function lastRequest(fetchMock) {
  const [url, options] = fetchMock.mock.calls.at(-1)
  return { url, options, body: options.body ? JSON.parse(options.body) : undefined }
}

describe('API health', () => {
  it('returns the health payload from the configured API', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: 'ok' }) })
    vi.stubGlobal('fetch', fetchMock)
    await expect(getHealth()).resolves.toEqual({ status: 'ok' })
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/health$/)
  })

  it('rejects unsuccessful health responses', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false }))
    await expect(getHealth()).rejects.toThrow('API health check failed')
  })
})

describe('auth API calls', () => {
  it('sends registration fields in the contract format', async () => {
    const fetchMock = stubFetch(201)
    await registerAccount({ email: 'a@example.com', password: 'p'.repeat(12), confirmPassword: 'p'.repeat(12), displayName: '' })
    const { url, options, body } = lastRequest(fetchMock)
    expect(url).toMatch(/\/api\/v1\/auth\/register$/)
    expect(options.method).toBe('POST')
    expect(body).toEqual({ email: 'a@example.com', password: 'p'.repeat(12), confirm_password: 'p'.repeat(12), display_name: null })
  })

  it('returns login tokens and sends refresh tokens in the body', async () => {
    const fetchMock = stubFetch(200, { access_token: 'a', refresh_token: 'r' })
    await expect(login('a@example.com', 'secret-password')).resolves.toMatchObject({ access_token: 'a' })
    await refreshSession('r')
    expect(lastRequest(fetchMock).body).toEqual({ token: 'r' })
  })

  it('sends the access token only as a bearer header', async () => {
    const fetchMock = stubFetch(200, { id: '1' })
    await getCurrentUser('access-token')
    expect(lastRequest(fetchMock).options.headers).toEqual({ Authorization: 'Bearer access-token' })
    await logout('access-token')
    const { url, options } = lastRequest(fetchMock)
    expect(url).toMatch(/\/auth\/logout$/)
    expect(options.headers.Authorization).toBe('Bearer access-token')
    expect(url).not.toContain('access-token')
  })

  it('sends one-time link tokens in the request body only', async () => {
    const fetchMock = stubFetch()
    await resetPassword('test-link-token', 'new-test-password')
    const { url, body } = lastRequest(fetchMock)
    expect(url).toMatch(/\/api\/v1\/auth\/password\/reset$/)
    expect(url).not.toContain('test-link-token')
    expect(body).toEqual({ token: 'test-link-token', new_password: 'new-test-password' })
    await requestVerificationEmail('a@example.com')
    expect(lastRequest(fetchMock).body).toEqual({ email: 'a@example.com' })
  })

  it('exposes status, code and field errors from the standard error body', async () => {
    stubFetch(400, { detail: { code: 'AUTH_INVALID_INPUT', message: 'Invalid input', fields: { email: 'bad' } } })
    const error = await registerAccount({}).catch((caught) => caught)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 400, code: 'AUTH_INVALID_INPUT', fields: { email: 'bad' }, message: 'Invalid input' })
  })

  it('keeps the status when the error has no JSON body', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 503 }))
    await expect(verifyEmail('test-link-token')).rejects.toMatchObject({ status: 503, code: null, fields: {} })
  })
})

describe('project API calls', () => {
    const accessToken = 'valid-token';

    it('lists projects with authorization header and cache control', async () => {
        const mockProjects = [{ id: 'p1', name: 'Project 1' }];
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => mockProjects,
        });
        vi.stubGlobal('fetch', fetchMock);

        const result = await listProjects(accessToken);
        expect(result).toEqual({ items: mockProjects, total: 1 });
        const [url, options] = fetchMock.mock.calls[0];
        expect(url).toMatch(/\/api\/v1\/projects$/);
        expect(options.headers.Authorization).toBe('Bearer valid-token');
        expect(options.cache).toBe('no-store');
    });

    it('gets a single project by id', async () => {
        const mockProject = { id: 'p1', name: 'Project 1', current_revision: 1 };
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => mockProject,
        });
        vi.stubGlobal('fetch', fetchMock);

        const result = await getProject(accessToken, 'p1');
        expect(result).toEqual(mockProject);
        expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/v1\/projects\/p1$/);
    });

    it('creates a project with trimmed name and null description if blank', async () => {
        const created = { id: 'p2', name: 'New Project', description: null, current_revision: 1 };
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => created,
        });
        vi.stubGlobal('fetch', fetchMock);

        const result = await createProject(accessToken, { name: '  New Project  ', description: '   ' });
        expect(result).toEqual(created);
        const [url, options] = fetchMock.mock.calls[0];
        expect(url).toMatch(/\/api\/v1\/projects$/);
        expect(options.method).toBe('POST');
        expect(JSON.parse(options.body)).toEqual({ name: 'New Project', description: null });
    });

    it('updates a project with patch payload', async () => {
        const updated = { id: 'p1', name: 'Renamed', description: 'Updated desc', current_revision: 2 };
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => updated,
        });
        vi.stubGlobal('fetch', fetchMock);

        const result = await updateProject(accessToken, 'p1', { name: 'Renamed', description: 'Updated desc' });
        expect(result).toEqual(updated);
        const [url, options] = fetchMock.mock.calls[0];
        expect(url).toMatch(/\/api\/v1\/projects\/p1$/);
        expect(options.method).toBe('PATCH');
        expect(JSON.parse(options.body)).toEqual({ name: 'Renamed', description: 'Updated desc' });
    });

    it('gets revision history for a project', async () => {
        const history = [
            { revision: 1, name: 'Initial', description: null, changed_at: '2026-11-08T00:00:00Z' },
            { revision: 2, name: 'Renamed', description: 'Updated', changed_at: '2026-11-08T01:00:00Z' },
        ];
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => history,
        });
        vi.stubGlobal('fetch', fetchMock);

        const result = await getProjectHistory(accessToken, 'p1');
        expect(result).toEqual(history);
        expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/v1\/projects\/p1\/history$/);
    });

    it('captures server error detail in AuthApiError', async () => {
        const fetchMock = vi.fn().mockResolvedValue({
            ok: false,
            status: 422,
            json: async () => ({ detail: 'Project name must contain 1 to 120 characters' }),
        });
        vi.stubGlobal('fetch', fetchMock);

        await expect(createProject(accessToken, { name: '' })).rejects.toMatchObject({
            status: 422,
            detail: 'Project name must contain 1 to 120 characters',
        });
    });

    describe('dataset API endpoints', () => {
        const projectId = 'proj-123';
        const datasetId = 'ds-456';

        it('creates a dataset with normalized rows', async () => {
            const rows = [{ row_number: 2, function_name: 'add', task_id: 'P01' }];
            const mockResponse = { dataset_id: datasetId, revision: 1, rows };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockResponse,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await createDataset(accessToken, projectId, { rows });
            expect(result).toEqual(mockResponse);
            const [url, options] = fetchMock.mock.calls[0];
            expect(url).toMatch(/\/api\/v1\/projects\/proj-123\/datasets$/);
            expect(options.method).toBe('POST');
            expect(JSON.parse(options.body)).toEqual({ rows });
            expect(options.headers.Authorization).toBe(`Bearer ${accessToken}`);
        });

        it('lists datasets for a project', async () => {
            const mockDatasets = [{ id: datasetId, project_id: projectId, current_revision: 1 }];
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockDatasets,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await listDatasets(accessToken, projectId);
            expect(result).toEqual(mockDatasets);
            expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/v1\/projects\/proj-123\/datasets$/);
        });

        it('gets a dataset preview by id', async () => {
            const mockVersion = { dataset_id: datasetId, revision: 1, rows: [] };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockVersion,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await getDataset(accessToken, projectId, datasetId);
            expect(result).toEqual(mockVersion);
            expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/v1\/projects\/proj-123\/datasets\/ds-456$/);
        });

        it('gets a specific dataset revision', async () => {
            const mockVersion = { dataset_id: datasetId, revision: 2, rows: [] };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockVersion,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await getDatasetVersion(accessToken, projectId, datasetId, 2);
            expect(result).toEqual(mockVersion);
            expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/v1\/projects\/proj-123\/datasets\/ds-456\/versions\/2$/);
        });

        it('submits row selection snapshot', async () => {
            const mockSelected = { dataset_id: datasetId, revision: 2, selected_rows: [2, 3] };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockSelected,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await selectDatasetRows(accessToken, projectId, datasetId, [2, 3]);
            expect(result).toEqual(mockSelected);
            const [url, options] = fetchMock.mock.calls[0];
            expect(url).toMatch(/\/api\/v1\/projects\/proj-123\/datasets\/ds-456\/selection$/);
            expect(options.method).toBe('POST');
            expect(JSON.parse(options.body)).toEqual({ row_numbers: [2, 3] });
        });

        it('links a reference source version to a dataset', async () => {
            const mockLinked = { dataset_id: datasetId, revision: 3, reference_source_id: 'src-789' };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockLinked,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await linkDatasetReference(accessToken, projectId, datasetId, 'src-789', 1);
            expect(result).toEqual(mockLinked);
            const [url, options] = fetchMock.mock.calls[0];
            expect(url).toMatch(/\/api\/v1\/projects\/proj-123\/datasets\/ds-456\/reference$/);
            expect(options.method).toBe('POST');
            expect(JSON.parse(options.body)).toEqual({ source_id: 'src-789', revision: 1 });
        });
    });

    describe('executions API (UC-08)', () => {
        const projectId = 'proj-123';
        const accessToken = 'valid-token';
        const executionId = 'exec-456';

        it('lists executions for a project', async () => {
            const mockExecutions = [{ id: executionId, status: 'RUNNING' }];
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockExecutions,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await listExecutions(accessToken, projectId);
            expect(result).toEqual(mockExecutions);
            expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/v1\/projects\/proj-123\/executions$/);
        });

        it('gets a single execution run by id', async () => {
            const mockExec = { id: executionId, status: 'RUNNING', cases: [] };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockExec,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await getExecution(accessToken, projectId, executionId);
            expect(result).toEqual(mockExec);
            expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/v1\/projects\/proj-123\/executions\/exec-456$/);
        });

        it('triggers an execution run with explicit generationRunId and default frozen snapshot nulls', async () => {
            const mockCreated = { id: executionId, status: 'QUEUED', generation_run_id: 'run-older' };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockCreated,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await triggerExecution(accessToken, 'proj 123', {
                generationRunId: 'run-older',
                suiteName: 'Regression Suite',
            });
            expect(result).toEqual(mockCreated);
            const [url, options] = fetchMock.mock.calls[0];
            expect(url).toMatch(/\/api\/v1\/projects\/proj%20123\/executions$/);
            expect(options.method).toBe('POST');
            expect(JSON.parse(options.body)).toEqual({
                generation_run_id: 'run-older',
                dataset_id: null,
                source_id: null,
                suite_name: 'Regression Suite',
            });
        });

        it('triggers an execution run with explicit override ids and null generation_run_id when omitted', async () => {
            const mockCreated = { id: executionId, status: 'QUEUED' };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockCreated,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await triggerExecution(accessToken, projectId, {
                datasetId: 'ds-1',
                sourceId: 'src-1',
                suiteName: 'Regression Suite',
            });
            expect(result).toEqual(mockCreated);
            const [url, options] = fetchMock.mock.calls[0];
            expect(url).toMatch(/\/api\/v1\/projects\/proj-123\/executions$/);
            expect(options.method).toBe('POST');
            expect(JSON.parse(options.body)).toEqual({
                generation_run_id: null,
                dataset_id: 'ds-1',
                source_id: 'src-1',
                suite_name: 'Regression Suite',
            });
        });

        it('cancels an eligible execution run with reason', async () => {
            const mockCancelled = { id: executionId, status: 'CANCELLED', cancel_reason: 'User cancelled' };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockCancelled,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await cancelExecution(accessToken, projectId, executionId, {
                reason: 'User cancelled',
            });
            expect(result).toEqual(mockCancelled);
            const [url, options] = fetchMock.mock.calls[0];
            expect(url).toMatch(/\/api\/v1\/projects\/proj-123\/executions\/exec-456\/cancel$/);
            expect(options.method).toBe('POST');
            expect(JSON.parse(options.body)).toEqual({
                reason: 'User cancelled',
            });
        });
    });

    describe('Evaluation & Assertion Review API helpers (FE-06)', () => {
        const projectId = 'proj 123';
        const runId = 'run/456';
        const accessToken = 'test-token';

        it('fetches run evaluation with optional execution_id query param', async () => {
            const mockEval = { project_id: projectId, run_id: runId, execution_id: 'exec-1', evaluation_scope: 'execution', metric_records: [] };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockEval,
            });
            vi.stubGlobal('fetch', fetchMock);

            const withExec = await getRunEvaluation(accessToken, projectId, runId, { executionId: 'exec-1' });
            expect(withExec).toEqual(mockEval);
            expect(fetchMock.mock.calls[0][0]).toMatch(
                /\/api\/v1\/projects\/proj%20123\/evaluations\/runs\/run%2F456\?execution_id=exec-1$/,
            );

            await getRunEvaluation(accessToken, projectId, runId);
            expect(fetchMock.mock.calls[1][0]).toMatch(
                /\/api\/v1\/projects\/proj%20123\/evaluations\/runs\/run%2F456$/,
            );
        });

        it('fetches assertion reviews for a run', async () => {
            const mockReviews = { project_id: projectId, run_id: runId, reviews: [] };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockReviews,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await getAssertionReviews(accessToken, projectId, runId);
            expect(result).toEqual(mockReviews);
            expect(fetchMock.mock.calls[0][0]).toMatch(
                /\/api\/v1\/projects\/proj%20123\/evaluations\/runs\/run%2F456\/assertion-reviews$/,
            );
        });

        it('upserts assertion reviews via PUT', async () => {
            const reviewsPayload = [{ assertion_id: 'AST-01', rubric_label: 'EFFECTIVE', notes: 'Solid check' }];
            const mockResponse = { project_id: projectId, run_id: runId, reviews: reviewsPayload };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockResponse,
            });
            vi.stubGlobal('fetch', fetchMock);

            const result = await upsertAssertionReviews(accessToken, projectId, runId, reviewsPayload);
            expect(result).toEqual(mockResponse);
            const [url, options] = fetchMock.mock.calls[0];
            expect(url).toMatch(
                /\/api\/v1\/projects\/proj%20123\/evaluations\/runs\/run%2F456\/assertion-reviews$/,
            );
            expect(options.method).toBe('PUT');
            expect(JSON.parse(options.body)).toEqual({ reviews: reviewsPayload });
        });
    });

    describe('Strategy Summary API helper (FE-02)', () => {
        const projectId = 'proj 123';
        const accessToken = 'test-token';

        it('fetches strategy summary with encoded projectId and optional scalar/array params', async () => {
            const mockSummary = {
                project_id: projectId,
                snapshot_id: null,
                experiment_id: 'exp-1',
                snapshot_ids: ['snap-1', 'snap-2'],
                total_runs: 4,
                provenance_conditions: [],
                missing_provenance_fields: [],
                groups: [],
            };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockSummary,
            });
            vi.stubGlobal('fetch', fetchMock);

            const baseResult = await getStrategySummary(accessToken, projectId);
            expect(baseResult).toEqual(mockSummary);
            expect(fetchMock.mock.calls[0][0]).toMatch(
                /\/api\/v1\/projects\/proj%20123\/reports\/strategy-summary$/,
            );

            await getStrategySummary(accessToken, projectId, {
                snapshotId: 'snap-0',
                experimentId: 'exp-1',
                snapshotIds: ['snap-1', 'snap-2'],
            });
            expect(fetchMock.mock.calls[1][0]).toMatch(
                /\/api\/v1\/projects\/proj%20123\/reports\/strategy-summary\?snapshot_id=snap-0&experiment_id=exp-1&snapshot_ids=snap-1&snapshot_ids=snap-2$/,
            );
        });

        it('omits snapshot_ids completely when empty or containing only blank/nullish values', async () => {
            const mockSummary = { project_id: projectId, groups: [] };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockSummary,
            });
            vi.stubGlobal('fetch', fetchMock);

            await getStrategySummary(accessToken, projectId, {
                experimentId: 'exp-1',
                snapshotIds: [],
            });
            expect(fetchMock.mock.calls[0][0]).toMatch(
                /\/api\/v1\/projects\/proj%20123\/reports\/strategy-summary\?experiment_id=exp-1$/,
            );

            await getStrategySummary(accessToken, projectId, {
                snapshotIds: ['', '   ', null, undefined],
            });
            expect(fetchMock.mock.calls[1][0]).toMatch(
                /\/api\/v1\/projects\/proj%20123\/reports\/strategy-summary$/,
            );
        });

        it('omits nullish scalar params while preserving snapshotIds and strips ALL sentinels', async () => {
            const mockSummary = { project_id: projectId, groups: [] };
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => mockSummary,
            });
            vi.stubGlobal('fetch', fetchMock);

            await getStrategySummary(accessToken, projectId, {
                snapshotId: null,
                experimentId: undefined,
                snapshotIds: ['snap-1', 'snap-2'],
            });
            expect(fetchMock.mock.calls[0][0]).toMatch(
                /\/api\/v1\/projects\/proj%20123\/reports\/strategy-summary\?snapshot_ids=snap-1&snapshot_ids=snap-2$/,
            );

            await getStrategySummary(accessToken, projectId, {
                snapshotId: 'ALL',
                experimentId: ' ALL ',
            });
            expect(fetchMock.mock.calls[1][0]).toMatch(
                /\/api\/v1\/projects\/proj%20123\/reports\/strategy-summary$/,
            );
        });

        it('rejects invalid strategy summary payloads missing groups array', async () => {
            const fetchMock = vi.fn().mockResolvedValue({
                ok: true,
                json: async () => ({ project_id: projectId }),
            });
            vi.stubGlobal('fetch', fetchMock);

            await expect(getStrategySummary(accessToken, projectId)).rejects.toThrow(
                'Invalid strategy summary response',
            );
        });

        it('supports string snapshotId and AbortSignal overloads on getStrategySummary, downloadStrategyComparisonCsv, and getRunEvaluation', async () => {
            const controller = new AbortController();
            const fetchMock = vi.fn().mockImplementation(async (url) => {
                if (url.includes('/strategy-comparison.csv')) {
                    return new Response('Strategy Key\r\n', {
                        status: 200,
                        headers: {
                            'Content-Type': 'text/csv; charset=utf-8',
                            'Content-Disposition': 'attachment; filename="comp.csv"',
                        },
                    });
                }
                if (url.includes('/evaluations/runs/')) {
                    return Response.json({ run_id: 'run-1', metric_records: [] });
                }
                return Response.json({ project_id: projectId, groups: [] });
            });
            vi.stubGlobal('fetch', fetchMock);

            await getStrategySummary(accessToken, projectId, 'snap-str-1', controller.signal);
            expect(fetchMock.mock.calls[0][0]).toMatch(/\/reports\/strategy-summary\?snapshot_id=snap-str-1$/);
            expect(fetchMock.mock.calls[0][1].signal).toBe(controller.signal);

            const file3Arg = await downloadStrategyComparisonCsv(accessToken, projectId, controller.signal);
            expect(file3Arg.filename).toBe('comp.csv');
            expect(fetchMock.mock.calls[1][0]).toMatch(/\/reports\/exports\/strategy-comparison\.csv$/);
            expect(fetchMock.mock.calls[1][1].signal).toBe(controller.signal);

            await downloadStrategyComparisonCsv(
                accessToken,
                projectId,
                {
                    snapshotId: 'snap-1',
                    experimentId: 'exp-1',
                    snapshotIds: ['s-a', 's-b'],
                    model: 'llama-3',
                    baselineStrategy: 'L1',
                    strategies: ['L1', 'L2'],
                },
                controller.signal,
            );
            expect(fetchMock.mock.calls[2][0]).toMatch(
                /\/reports\/exports\/strategy-comparison\.csv\?snapshot_id=snap-1&experiment_id=exp-1&snapshot_ids=s-a&snapshot_ids=s-b&model=llama-3&baseline_strategy=L1&strategies=L1&strategies=L2$/,
            );

            await getRunEvaluation(accessToken, projectId, 'run-1', controller.signal);
            expect(fetchMock.mock.calls[3][0]).toMatch(/\/evaluations\/runs\/run-1$/);
            expect(fetchMock.mock.calls[3][1].signal).toBe(controller.signal);
        });
    });
});
