import { describe, expect, it } from 'vitest';
import { snapshotAsNewProject } from './historySnapshot';
import { applyStationsToProject, gridCellBounds, gridCellPixelBounds, isCurrentSimulationBaseline, parseOptimizationSettings, restoreStationsToProject, selectedCandidateCost } from './optimizationWorkflow';
import type { Experiment, Project, Station } from './types';

const station = (id: string, x: number): Station => ({ id, name: id, x, y: 10, z: 20, enabled: true, txPowerDbm: 20, feederLossDb: 0, antenna: { kind: 'omni', gainDbi: 2, azimuthDeg: 0, downtiltDeg: 0, hpbwHDeg: 360, hpbwVDeg: 180, maxAttenuationDb: 0 } });
const project: Project = { id: 'campus', name: '园区', schemaVersion: 1, revision: 1, createdAt: 't', updatedAt: 't', scene: { widthM: 100, heightM: 80, buildings: [], stations: [station('old', 10)], candidates: [], }, radioConfig: { frequencyHz: 2.4e9, bandwidthHz: 20e6, noiseFigureDb: 7, receiverGainDbi: 0, gridStepM: 5, receiverHeightM: 1.5, rxThresholdDbm: -95, sinrThresholdDb: 5, model: 'log-distance', pathLossExponent: 2.7, referenceDistanceM: 1 } };
const experiment = (inputSnapshot: Project, kind: Experiment['kind'] = 'simulation'): Experiment => ({ id: 'sim-1', kind, inputHash: 'hash', commonInputHash: 'common', projectId: inputSnapshot.id, inputSnapshot, seed: 0, softwareVersion: '1.0.0', modelVersion: 'engineering-v1', createdAt: 'now', status: 'succeeded', summary: { status: 'ok', coverageRatio: 0.5, validAreaM2: 10, coveredAreaM2: 5, validPointCount: 10, rxP10Dbm: -90, sinrP10Db: 2, rateP50Bps: 100, stationCount: 1, totalPowerMw: 100 } });

describe('optimization workflow', () => {
  it('accepts only the successful simulation snapshot matching current radio and scene inputs', () => {
    expect(isCurrentSimulationBaseline(project, experiment(project))).toBe(true);
    expect(isCurrentSimulationBaseline(project, experiment(project, 'optimization'))).toBe(false);
    expect(isCurrentSimulationBaseline({ ...project, radioConfig: { ...project.radioConfig, gridStepM: 10 } }, experiment(project))).toBe(false);
    expect(isCurrentSimulationBaseline(project, experiment({ ...project, scene: { ...project.scene, stations: [station('old', 11)] } }))).toBe(false);
    const twoStations = { ...project, scene: { ...project.scene, stations: [station('z-site', 20), station('a-site', 30)] } };
    const reordered = { ...twoStations, scene: { ...twoStations.scene, stations: [...twoStations.scene.stations].reverse() } };
    expect(isCurrentSimulationBaseline(reordered, experiment(twoStations))).toBe(true);
  });

  it('keeps preview pure and applies/restores only stations while preserving later edits', () => {
    const original = structuredClone(project);
    const plan = [station('candidate-1', 40)];
    expect(project.scene.stations[0].id).toBe('old');
    const applied = applyStationsToProject(project, plan);
    expect(applied.scene.stations).toEqual(plan);
    expect(applied.scene.buildings).toBe(project.scene.buildings);
    const edited = { ...applied, name: '优化后重新命名', scene: { ...applied.scene, widthM: 120 } };
    const restored = restoreStationsToProject(edited, original.scene.stations);
    expect(restored.scene.stations).toEqual(original.scene.stations);
    expect(restored.scene.widthM).toBe(120);
    expect(restored.name).toBe('优化后重新命名');
    expect(project.scene.stations[0].id).toBe('old');
  });

  it('rejects blank numeric settings and reports candidate cost only for matching legal placements', () => {
    expect(parseOptimizationSettings({ baselineId: 'sim-1', maxStations: '', coverageTarget: '95', maxEvaluations: '20', timeLimitSeconds: '5' })).toEqual({ ok: false, error: expect.any(String) });
    const candidate = { id: 'old', name: '候选', x: 10, y: 10, z: 20, allowedPowerDbm: [20], cost: 7 };
    const withCandidate = { ...project, scene: { ...project.scene, candidates: [candidate] } };
    expect(selectedCandidateCost(withCandidate, withCandidate.scene.stations)).toBe(7);
    expect(selectedCandidateCost(withCandidate, [station('old', 11)])).toBeNull();
    expect(selectedCandidateCost(withCandidate, [{ ...station('old', 10), txPowerDbm: 21 }])).toBeNull();
  });

  it('preserves the legacy request shape when strategy controls are omitted', () => {
    const parsed = parseOptimizationSettings({ baselineId: 'sim-1', maxStations: '3', coverageTarget: '95', maxEvaluations: '300', timeLimitSeconds: '60' });
    expect(parsed).toEqual({ ok: true, value: { baselineId: 'sim-1', maxStations: 3, coverageTarget: 0.95, maxEvaluations: 300, timeLimitSeconds: 60, tolerance: 1e-9 } });
  });

  it('parses explicit multi-start settings with a signed safe integer seed', () => {
    const parsed = parseOptimizationSettings({ baselineId: 'sim-1', maxStations: '3', coverageTarget: '95', maxEvaluations: '300', timeLimitSeconds: '60', strategy: 'multistart', seed: '-9007199254740991', startCount: '4' });
    expect(parsed).toEqual({ ok: true, value: { baselineId: 'sim-1', maxStations: 3, coverageTarget: 0.95, maxEvaluations: 300, timeLimitSeconds: 60, tolerance: 1e-9, strategy: 'multistart', seed: Number.MIN_SAFE_INTEGER, startCount: 4 } });
  });

  it('accepts the upper safe seed bound and supplies contract defaults for omitted controls', () => {
    const parsed = parseOptimizationSettings({ baselineId: 'sim-1', maxStations: '3', coverageTarget: '95', maxEvaluations: '300', timeLimitSeconds: '60', strategy: 'multistart', seed: String(Number.MAX_SAFE_INTEGER) });
    expect(parsed).toMatchObject({ ok: true, value: { strategy: 'multistart', seed: Number.MAX_SAFE_INTEGER, startCount: 4 } });
  });

  it('includes explicit legacy controls without changing the default behavior', () => {
    const parsed = parseOptimizationSettings({ baselineId: 'sim-1', maxStations: '3', coverageTarget: '95', maxEvaluations: '300', timeLimitSeconds: '60', strategy: 'legacy', seed: '0', startCount: '4' });
    expect(parsed).toMatchObject({ ok: true, value: { strategy: 'legacy', seed: 0, startCount: 4 } });
  });

  it.each([
    ['unsafe seed', { strategy: 'multistart', seed: '9007199254740992', startCount: '4' }],
    ['fractional seed', { strategy: 'multistart', seed: '1.5', startCount: '4' }],
    ['empty seed', { strategy: 'multistart', seed: '', startCount: '4' }],
    ['fractional start count', { strategy: 'multistart', seed: '1', startCount: '1.5' }],
    ['start count below range', { strategy: 'multistart', seed: '1', startCount: '0' }],
    ['start count above range', { strategy: 'multistart', seed: '1', startCount: '17' }],
    ['unknown strategy', { strategy: 'parallel', seed: '1', startCount: '4' }],
  ])('rejects invalid search settings (%s)', (_label, extra) => {
    const parsed = parseOptimizationSettings({ baselineId: 'sim-1', maxStations: '3', coverageTarget: '95', maxEvaluations: '300', timeLimitSeconds: '60', ...extra });
    expect(parsed).toMatchObject({ ok: false, error: expect.any(String) });
  });

  it('keeps a partial edge cell at its true physical width when the scene is not divisible by grid step', () => {
    expect(gridCellBounds(2, 5, 13)).toEqual([10, 13]);
    expect(gridCellBounds(0, 5, 13)).toEqual([0, 5]);
    expect(gridCellPixelBounds(2, 5, 13, 8)).toEqual([80, 104]);
  });
});

describe('history snapshot loading', () => {
  it('creates a new unsaved project identity from immutable experiment input without mutating history', () => {
    const source = experiment(project);
    const copy = snapshotAsNewProject(source, '2026-10-01T12:00:00.000Z');
    expect(copy.id).toBe('');
    expect(copy.revision).toBe(0);
    expect(copy.createdAt).toBe('2026-10-01T12:00:00.000Z');
    expect(copy.updatedAt).toBe(copy.createdAt);
    expect(copy.name).toBe(project.name);
    expect(copy.scene).toEqual(source.inputSnapshot.scene);
    expect(copy.scene).not.toBe(source.inputSnapshot.scene);
    expect(source.inputSnapshot.id).toBe('campus');
  });
});
