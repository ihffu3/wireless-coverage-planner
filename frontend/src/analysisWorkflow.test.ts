import { describe, expect, it } from 'vitest';
import type { Project } from './types';
import {
  canApplyCalibration,
  parseCalibrationOptions,
  parseConvergenceSteps,
  parseHeightLevels,
  parseAnalysisThresholds,
  parseMeasurementFile,
  prepareLayerProject,
  runLayerAnalysis,
} from './analysisWorkflow';
import type { AnalysisGroup, Experiment, Job, SimulationResult } from './types';

const project: Project = {
  id: 'p1', name: '工程', schemaVersion: 1, revision: 3,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-02T00:00:00Z',
  scene: { widthM: 250, heightM: 110, buildings: [], stations: [], candidates: [] },
  radioConfig: { frequencyHz: 2.4e9, bandwidthHz: 20e6, noiseFigureDb: 7,
    receiverGainDbi: 0, gridStepM: 10, receiverHeightM: 1.5, rxThresholdDbm: -70,
    sinrThresholdDb: 0, model: 'log-distance', pathLossExponent: 2, referenceDistanceM: 1 },
};

describe('analysis input parsing', () => {
  it('accepts only 2–8 strictly descending grid steps within the point budget', () => {
    expect(parseConvergenceSteps(['20', '10', '5'], project)).toMatchObject({ ok: true, values: [20, 10, 5] });
    expect(parseConvergenceSteps(['10', '10'], project).ok).toBe(false);
    expect(parseConvergenceSteps(['10', '20'], project).ok).toBe(false);
    expect(parseConvergenceSteps(['10'], project).ok).toBe(false);
    expect(parseConvergenceSteps(['0.5', '0.25'], project).ok).toBe(false);
    expect(parseConvergenceSteps(['501', '500'], project).ok).toBe(false);
    expect(parseConvergenceSteps(['1', '0.5'], { ...project, scene: { ...project.scene, widthM: 250, heightM: 250 } })).toMatchObject({ ok: false, error: '该网格超过 100000 个点，请增大步长。' });
    expect(parseConvergenceSteps(['10', '5', '2', '1', '0.5', '0.25', '0.125', '0.0625', '0.03125'], project).ok).toBe(false);
  });

  it('accepts 2–8 distinct absolute heights in range', () => {
    expect(parseHeightLevels(['1.5', '20'], project)).toMatchObject({ ok: true, values: [1.5, 20] });
    expect(parseHeightLevels(['1.5', '1.5'], project).ok).toBe(false);
    expect(parseHeightLevels(['-1', '20'], project).ok).toBe(false);
    expect(parseHeightLevels(['0', '501'], project).ok).toBe(false);
  });

  it('keeps each layer immutable and changes only its requested radio setting', () => {
    const grid = prepareLayerProject(project, 'convergence', 5);
    const height = prepareLayerProject(project, 'height', 20);
    expect(grid.radioConfig.gridStepM).toBe(5);
    expect(grid.radioConfig.receiverHeightM).toBe(project.radioConfig.receiverHeightM);
    expect(height.radioConfig.receiverHeightM).toBe(20);
    expect(height.radioConfig.gridStepM).toBe(project.radioConfig.gridStepM);
    expect(project.radioConfig.gridStepM).toBe(10);
    expect(project.radioConfig.receiverHeightM).toBe(1.5);
  });

  it('validates thresholds, safe integer seeds and calibration split', () => {
    expect(parseCalibrationOptions({ seed: '-4', validationFraction: '0.25' })).toEqual({ ok: true, values: { seed: -4, validationFraction: 0.25 } });
    expect(parseCalibrationOptions({ seed: '9007199254740992', validationFraction: '0.25' }).ok).toBe(false);
    expect(parseCalibrationOptions({ seed: '0.5', validationFraction: '0.25' }).ok).toBe(false);
    expect(parseCalibrationOptions({ seed: '0', validationFraction: '0' }).ok).toBe(false);
    expect(parseCalibrationOptions({ seed: '0', validationFraction: '0.5001' }).ok).toBe(false);
    expect(parseAnalysisThresholds({ coverageDifferencePp: '0.5', validAreaDifferenceRatio: '0.005' }).ok).toBe(true);
    expect(parseAnalysisThresholds({ coverageDifferencePp: '100.1', validAreaDifferenceRatio: '0.5' }).ok).toBe(false);
    expect(parseAnalysisThresholds({ coverageDifferencePp: '1', validAreaDifferenceRatio: '1.1' }).ok).toBe(false);
  });

  it('bounds file size and parsed JSON row shape before server validation', () => {
    expect(parseMeasurementFile('samples.json', '\ufeff[]')).toMatchObject({ ok: true, values: { format: 'json', measurements: [] } });
    expect(parseMeasurementFile('samples.json', '[1]').ok).toBe(false);
    expect(parseMeasurementFile('samples.csv', 'a,b\r\n1,2\r\n3,4\r\n').ok).toBe(true);
    expect(parseMeasurementFile('samples.csv', 'a,b\r\n"unterminated').ok).toBe(false);
    expect(parseMeasurementFile('samples.xml', '<x/>').ok).toBe(false);
    expect(parseMeasurementFile('samples.json', '[]', 2 * 1024 * 1024 + 1).ok).toBe(false);
  });
});

describe('calibration application gate', () => {
  it('requires matching session, clean drafts, idle panel and identical simulation inputs', () => {
    const record = { calibrationId: 'cal-1', projectSnapshot: structuredClone(project), fit: {} } as never;
    const ready = { currentProject: project, currentSessionKey: 'session-1', recordSessionKey: 'session-1', hasPendingDraft: false, busy: false, record };
    expect(canApplyCalibration(ready).allowed).toBe(true);
    expect(canApplyCalibration({ ...ready, currentSessionKey: 'session-2' }).allowed).toBe(false);
    expect(canApplyCalibration({ ...ready, hasPendingDraft: true }).allowed).toBe(false);
    expect(canApplyCalibration({ ...ready, busy: true }).allowed).toBe(false);
    expect(canApplyCalibration({ ...ready, currentProject: { ...project, radioConfig: { ...project.radioConfig, frequencyHz: 5e9 } } }).allowed).toBe(false);
  });
});

const stats = { status: 'ok' as const, coverageRatio: 0.5, validAreaM2: 100, coveredAreaM2: 50,
  validPointCount: 100, rxP10Dbm: -90, sinrP10Db: 2, rateP50Bps: 100,
  stationCount: 1, totalPowerMw: 100 };
const result: SimulationResult = { modelVersion: 'v1', inputHash: 'hash', commonInputHash: 'common',
  grid: { columns: 25, rows: 11, stepM: 10, receiverHeightM: 1.5 }, points: [], stats };
const experiment = (id: string): Experiment => ({ id, kind: 'simulation', inputHash: 'hash', commonInputHash: 'common',
  projectId: project.id, inputSnapshot: project, seed: 0, softwareVersion: '1', modelVersion: 'v1',
  createdAt: 'now', status: 'succeeded', summary: stats });
const group: AnalysisGroup = { id: 'group-1', kind: 'convergence', createdAt: 'now', softwareVersion: '1',
  modelVersion: 'v1', analysisVersion: 'analysis-v1', normalizedInputHash: 'hash',
  thresholds: { coverageDifferencePp: 0.5, validAreaDifferenceRatio: 0.005 }, layers: [],
  adjacentDifferences: [], converged: true, limitations: [] };

describe('sequential layer analysis', () => {
  it('creates experiments in requested order and groups only after every layer succeeds', async () => {
    const submitted: Project[] = [];
    const grouped: string[][] = [];
    const api = {
      submit: async (input: Project) => { submitted.push(input); return { jobId: `job-${submitted.length}` }; },
      job: async (id: string): Promise<Job> => ({ id, kind: 'simulation', status: 'succeeded', progress: 1, stage: '', experimentId: id.replace('job-', 'exp-'), error: null }),
      cancel: async (id: string): Promise<Job> => ({ id, kind: 'simulation', status: 'cancelled', progress: 1, stage: '', experimentId: null, error: null }),
      experiment: async (id: string) => experiment(id), result: async () => result,
      createAnalysisGroup: async (payload: { experimentIds: string[] }) => { grouped.push(payload.experimentIds); return group; },
    };
    const outcome = await runLayerAnalysis({ kind: 'convergence', project, levels: [20, 10], thresholds: group.thresholds, api, signal: new AbortController().signal, pollIntervalMs: 0 });
    expect(submitted.map(input => input.radioConfig.gridStepM)).toEqual([20, 10]);
    expect(outcome.layers.map(layer => layer.experiment.id)).toEqual(['exp-1', 'exp-2']);
    expect(grouped).toEqual([['exp-1', 'exp-2']]);
    expect(outcome.group).toBe(group);
  });

  it('preserves completed layers but never creates a group when a later job fails', async () => {
    let submissions = 0;
    let groups = 0;
    const api = {
      submit: async () => ({ jobId: `job-${++submissions}` }),
      job: async (id: string): Promise<Job> => id === 'job-1'
        ? { id, kind: 'simulation', status: 'succeeded', progress: 1, stage: '', experimentId: 'exp-1', error: null }
        : { id, kind: 'simulation', status: 'failed', progress: 1, stage: '', experimentId: null, error: '仿真错误' },
      cancel: async (id: string): Promise<Job> => ({ id, kind: 'simulation', status: 'cancelled', progress: 1, stage: '', experimentId: null, error: null }),
      experiment: async (id: string) => experiment(id), result: async () => result,
      createAnalysisGroup: async () => { groups += 1; return group; },
    };
    const failure = await runLayerAnalysis({ kind: 'height', project, levels: [1.5, 20], thresholds: group.thresholds, api, signal: new AbortController().signal, pollIntervalMs: 0 }).catch(error => error);
    expect(failure.message).toBe('仿真错误');
    expect(failure.partialLayers).toHaveLength(1);
    expect(groups).toBe(0);
  });

  it('does not create a group after a failed layer and cancels an owned running job on abort', async () => {
    const controller = new AbortController();
    let groups = 0;
    let cancels = 0;
    const api = {
      submit: async () => ({ jobId: 'job-owned' }),
      job: async (): Promise<Job> => { setTimeout(() => controller.abort(), 5); return { id: 'job-owned', kind: 'simulation', status: 'running', progress: 0.2, stage: 'simulating', experimentId: null, error: null }; },
      cancel: async (id: string): Promise<Job> => { cancels += 1; return { id, kind: 'simulation', status: 'cancelled', progress: 0.2, stage: '', experimentId: null, error: null }; },
      experiment: async () => experiment('unused'), result: async () => result,
      createAnalysisGroup: async () => { groups += 1; return group; },
    };
    await expect(runLayerAnalysis({ kind: 'height', project, levels: [1.5, 20], thresholds: group.thresholds, api, signal: controller.signal, pollIntervalMs: 25 })).rejects.toThrow('分析已取消');
    expect(cancels).toBe(1);
    expect(groups).toBe(0);
  });

  it('times out a nonterminal owned job, cancels it and never creates a group', async () => {
    let groups = 0;
    let cancels = 0;
    const api = {
      submit: async () => ({ jobId: 'job-timeout' }),
      job: async (_id: string, signal?: AbortSignal): Promise<Job> => new Promise((_resolve, reject) => {
        signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true });
      }),
      cancel: async (id: string): Promise<Job> => { cancels += 1; return { id, kind: 'simulation', status: 'cancelled', progress: 0, stage: '', experimentId: null, error: null }; },
      experiment: async () => experiment('unused'), result: async () => result,
      createAnalysisGroup: async () => { groups += 1; return group; },
    };
    const failure = await runLayerAnalysis({ kind: 'height', project, levels: [1.5, 20], thresholds: group.thresholds, api, signal: new AbortController().signal, timeoutMs: 10, pollIntervalMs: 0 }).catch(error => error);
    expect(failure.message).toContain('分析超时');
    expect(failure.groupStatusUnknown).toBe(false);
    expect(cancels).toBe(1);
    expect(groups).toBe(0);
  });
});
