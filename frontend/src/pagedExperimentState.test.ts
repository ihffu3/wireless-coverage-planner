import { describe, expect, it, vi } from 'vitest';
import type { Experiment, ExperimentSummary, ExperimentSummaryPage, OptimizationResult, SimulationResult } from './types';
import { ExperimentBrowserController, type ExperimentBrowserApi } from './pagedExperimentState';

const summary = (id: string, projectId = 'p1'): ExperimentSummary => ({
  id, kind: 'simulation', inputHash: `hash-${id}`, commonInputHash: 'common', projectId, projectName: `Project ${projectId}`,
  seed: 0, softwareVersion: 'v', modelVersion: 'm', createdAt: '2026-01-01T00:00:00Z', status: 'succeeded',
  summary: { status: 'ok', coverageRatio: 1, validAreaM2: 1, coveredAreaM2: 1, validPointCount: 1, rxP10Dbm: null,
    sinrP10Db: null, rateP50Bps: null, stationCount: 1, totalPowerMw: 1 },
});
const project = { id: 'p1', name: 'P', schemaVersion: 1 as const, revision: 1, createdAt: '', updatedAt: '',
  scene: { widthM: 1, heightM: 1, buildings: [], stations: [], candidates: [] },
  radioConfig: { frequencyHz: 1, bandwidthHz: 1, noiseFigureDb: 1, receiverGainDbi: 0, gridStepM: 1,
    receiverHeightM: 1, rxThresholdDbm: -90, sinrThresholdDb: 0, model: 'free-space' as const,
    pathLossExponent: 2, referenceDistanceM: 1 } };
const detail = (id: string): Experiment => ({ ...summary(id), inputSnapshot: project });
const simulationResult = { modelVersion: 'm', inputHash: 'h', commonInputHash: 'c', grid: { columns: 1, rows: 1, stepM: 1,
  receiverHeightM: 1 }, points: [], stats: detail('x').summary } as SimulationResult;
const page = (items: ExperimentSummary[], nextCursor: string | null, snapshotAt = 'snapshot'): ExperimentSummaryPage => ({ items, nextCursor, snapshotAt });
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

describe('ExperimentBrowserController', () => {
  it('does not request while disabled and binds server-side project and kind filters', async () => {
    const experimentSummaries = vi.fn(async (query): Promise<ExperimentSummaryPage> => page([summary('a')], null));
    const api = { experimentSummaries, experiment: vi.fn(), experimentResult: vi.fn() } as unknown as ExperimentBrowserApi;
    const browser = new ExperimentBrowserController(api);
    browser.configure('p1', 's1', false);
    expect(experimentSummaries).not.toHaveBeenCalled();
    browser.configure('p1', 's1', true);
    await vi.waitFor(() => expect(browser.getSnapshot().records).toHaveLength(1));
    browser.setScope('all');
    await vi.waitFor(() => expect(experimentSummaries).toHaveBeenCalledTimes(2));
    browser.setKind('optimization');
    await vi.waitFor(() => expect(experimentSummaries).toHaveBeenCalledTimes(3));
    expect(experimentSummaries.mock.calls[0][0]).toEqual({ limit: 25, projectId: 'p1' });
    expect(experimentSummaries.mock.calls[1][0]).toEqual({ limit: 25 });
    expect(experimentSummaries.mock.calls[2][0]).toEqual({ limit: 25, kind: 'optimization' });
  });

  it('keeps the displayed page when a next-page request fails and reuses the snapshot for navigation', async () => {
    const experimentSummaries = vi.fn<ExperimentBrowserApi['experimentSummaries']>()
      .mockResolvedValueOnce(page([summary('a')], 'cursor-2'))
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(page([summary('b')], 'cursor-3'))
      .mockResolvedValueOnce(page([summary('a')], 'cursor-2'));
    const browser = new ExperimentBrowserController({ experimentSummaries, experiment: vi.fn(), experimentResult: vi.fn() });
    browser.configure('p1', 's1', true);
    await vi.waitFor(() => expect(browser.getSnapshot().records[0]?.id).toBe('a'));
    browser.nextPage();
    await vi.waitFor(() => expect(browser.getSnapshot().error).toContain('offline'));
    expect(browser.getSnapshot().pageNumber).toBe(1);
    expect(browser.getSnapshot().records[0]?.id).toBe('a');
    browser.nextPage();
    await vi.waitFor(() => expect(browser.getSnapshot().pageNumber).toBe(2));
    browser.previousPage();
    await vi.waitFor(() => expect(browser.getSnapshot().pageNumber).toBe(1));
    expect(experimentSummaries.mock.calls.slice(1).map(call => call[0])).toEqual([
      { limit: 25, cursor: 'cursor-2', projectId: 'p1' },
      { limit: 25, cursor: 'cursor-2', projectId: 'p1' },
    ]);
  });

  it('ignores a stale list response after session change even if the API ignores abort', async () => {
    const late = deferred<ExperimentSummaryPage>();
    const experimentSummaries = vi.fn<ExperimentBrowserApi['experimentSummaries']>()
      .mockReturnValueOnce(late.promise).mockResolvedValueOnce(page([summary('new')], null));
    const browser = new ExperimentBrowserController({ experimentSummaries, experiment: vi.fn(), experimentResult: vi.fn() });
    browser.configure('p1', 'session-1', true);
    browser.configure('p1', 'session-2', true);
    await vi.waitFor(() => expect(browser.getSnapshot().records[0]?.id).toBe('new'));
    late.resolve(page([summary('stale')], null));
    await Promise.resolve();
    expect(browser.getSnapshot().records.map(row => row.id)).toEqual(['new']);
  });

  it('guards every detail await so an old result cannot replace the newly selected record', async () => {
    const oldDetail = deferred<Experiment>();
    const oldResult = deferred<SimulationResult | OptimizationResult>();
    const api = {
      experimentSummaries: vi.fn(async () => page([summary('old'), summary('new')], null)),
      experiment: vi.fn((id: string) => id === 'old' ? oldDetail.promise : Promise.resolve(detail('new'))),
      experimentResult: vi.fn((id: string) => id === 'old' ? oldResult.promise : Promise.resolve(simulationResult)),
    } as ExperimentBrowserApi;
    const browser = new ExperimentBrowserController(api);
    browser.configure('p1', 's1', true);
    await vi.waitFor(() => expect(browser.getSnapshot().records).toHaveLength(2));
    browser.select('old');
    browser.select('new');
    await vi.waitFor(() => expect(browser.getSnapshot().selected?.id).toBe('new'));
    oldDetail.resolve(detail('old'));
    await Promise.resolve();
    oldResult.resolve(simulationResult);
    await Promise.resolve();
    expect(browser.getSnapshot().selected?.id).toBe('new');
  });

  it('retries the failed detail path for the selected experiment', async () => {
    const experimentResult = vi.fn<ExperimentBrowserApi['experimentResult']>()
      .mockRejectedValueOnce(new Error('result offline')).mockResolvedValueOnce(simulationResult);
    const browser = new ExperimentBrowserController({
      experimentSummaries: vi.fn(async () => page([summary('a')], null)),
      experiment: vi.fn(async () => detail('a')),
      experimentResult,
    });
    browser.configure('p1', 's1', true);
    await vi.waitFor(() => expect(browser.getSnapshot().records).toHaveLength(1));
    browser.select('a');
    await vi.waitFor(() => expect(browser.getSnapshot().error).toContain('result offline'));
    browser.retry();
    await vi.waitFor(() => expect(browser.getSnapshot().selectedResult).toBe(simulationResult));
    expect(experimentResult).toHaveBeenCalledTimes(2);
  });

  it('rejects a stale result response after the selection changes during the result await', async () => {
    const staleResult = deferred<SimulationResult | OptimizationResult>();
    const experimentResult = vi.fn((id: string) => id === 'a' ? staleResult.promise : Promise.resolve(simulationResult));
    const browser = new ExperimentBrowserController({
      experimentSummaries: vi.fn(async () => page([summary('a'), summary('b')], null)),
      experiment: vi.fn(async (id: string) => detail(id)),
      experimentResult,
    });
    browser.configure('p1', 's1', true);
    await vi.waitFor(() => expect(browser.getSnapshot().records).toHaveLength(2));
    browser.select('a');
    await vi.waitFor(() => expect(experimentResult).toHaveBeenCalledWith('a', expect.any(AbortSignal)));
    browser.select('b');
    await vi.waitFor(() => expect(browser.getSnapshot().selected?.id).toBe('b'));
    staleResult.resolve({ ...simulationResult, inputHash: 'stale' });
    await Promise.resolve();
    expect(browser.getSnapshot().selectedResult).toBe(simulationResult);
  });

  it('invalidates in-flight details when server filters change', async () => {
    const stale = deferred<Experiment>();
    const experiment = vi.fn((id: string) => id === 'a' ? stale.promise : Promise.resolve(detail(id)));
    const experimentSummaries = vi.fn<ExperimentBrowserApi['experimentSummaries']>()
      .mockResolvedValueOnce(page([summary('a')], null))
      .mockResolvedValueOnce(page([summary('b', 'p2')], null));
    const browser = new ExperimentBrowserController({ experimentSummaries, experiment, experimentResult: vi.fn(async () => simulationResult) });
    browser.configure('p1', 's1', true);
    await vi.waitFor(() => expect(browser.getSnapshot().records[0]?.id).toBe('a'));
    browser.select('a');
    browser.setScope('all');
    await vi.waitFor(() => expect(browser.getSnapshot().records[0]?.id).toBe('b'));
    stale.resolve(detail('a'));
    await Promise.resolve();
    expect(browser.getSnapshot().selected).toBeNull();
    expect(experiment).toHaveBeenCalledTimes(1);
  });

  it.each(['scope', 'kind', 'refresh'] as const)('clears detail busy after an in-flight detail is invalidated by %s', async boundary => {
    const late = deferred<Experiment>();
    const experimentSummaries = vi.fn<ExperimentBrowserApi['experimentSummaries']>()
      .mockResolvedValueOnce(page([summary('a')], null))
      .mockResolvedValue(page([summary('b', 'p2')], null));
    const browser = new ExperimentBrowserController({
      experimentSummaries,
      experiment: vi.fn(() => late.promise),
      experimentResult: vi.fn(async () => simulationResult),
    });
    browser.configure('p1', 's1', true);
    await vi.waitFor(() => expect(browser.getSnapshot().records[0]?.id).toBe('a'));
    browser.select('a');
    expect(browser.getSnapshot().detailLoading).toBe(true);

    if (boundary === 'scope') browser.setScope('all');
    else if (boundary === 'kind') browser.setKind('optimization');
    else await browser.refresh();

    await vi.waitFor(() => expect(browser.getSnapshot().records[0]?.id).toBe('b'));
    expect(browser.getSnapshot().detailLoading).toBe(false);
    expect(browser.getSnapshot().selected).toBeNull();
    late.resolve(detail('a'));
    await Promise.resolve();
    expect(browser.getSnapshot().detailLoading).toBe(false);
    expect(browser.getSnapshot().selected).toBeNull();
    expect(browser.getSnapshot().selectedResult).toBeNull();
  });
});
