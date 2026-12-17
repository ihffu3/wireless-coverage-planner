import type { Experiment, OptimizationRequest, Project, Station } from './types';

function inputProjection(project: Project) {
  const { scene, radioConfig } = project;
  const byId = <T extends { id: string }>(items: T[]) => items.map(item => structuredClone(item)).sort((a, b) => a.id.localeCompare(b.id));
  return {
    scene: {
      widthM: scene.widthM,
      heightM: scene.heightM,
      buildings: byId(scene.buildings).map(({ name: _name, ...input }) => input),
      stations: byId(scene.stations).map(({ name: _name, ...input }) => input),
      candidates: byId(scene.candidates).map(candidate => ({ ...candidate, allowedPowerDbm: [...candidate.allowedPowerDbm].sort((a, b) => a - b) })).map(({ name: _name, ...input }) => input),
    },
    radioConfig,
  };
}

export function sameSimulationInputs(left: Project, right: Project): boolean {
  return JSON.stringify(inputProjection(left)) === JSON.stringify(inputProjection(right));
}

export function isCurrentSimulationBaseline(project: Project, experiment: Experiment | null): experiment is Experiment {
  return Boolean(experiment && experiment.kind === 'simulation' && experiment.status === 'succeeded' &&
    experiment.projectId === project.id && experiment.inputSnapshot.id === project.id && sameSimulationInputs(project, experiment.inputSnapshot));
}

export function applyStationsToProject(project: Project, stations: Station[]): Project {
  return { ...project, scene: { ...project.scene, stations: structuredClone(stations) } };
}

export function restoreStationsToProject(project: Project, stations: Station[]): Project {
  return { ...project, scene: { ...project.scene, stations: structuredClone(stations) } };
}

export function selectedCandidateCost(project: Project, stations: Station[]): number | null {
  const candidates = new Map(project.scene.candidates.map(candidate => [candidate.id, candidate]));
  const enabled = stations.filter(station => station.enabled);
  if (new Set(enabled.map(station => station.id)).size !== enabled.length) return null;
  let total = 0;
  for (const station of enabled) {
    const candidate = candidates.get(station.id);
    if (!candidate || Math.abs(station.x - candidate.x) > 1e-9 || Math.abs(station.y - candidate.y) > 1e-9 || Math.abs(station.z - candidate.z) > 1e-9 || !candidate.allowedPowerDbm.some(value => Math.abs(value - station.txPowerDbm) <= 1e-9)) return null;
    total += candidate.cost;
  }
  return total;
}

export function parseOptimizationSettings(input: { baselineId: string; maxStations: string; coverageTarget: string; maxEvaluations: string; timeLimitSeconds: string; strategy?: string; seed?: string; startCount?: string }): { ok: true; value: OptimizationRequest } | { ok: false; error: string; field?: 'strategy' | 'seed' | 'startCount' } {
  if ([input.baselineId, input.maxStations, input.coverageTarget, input.maxEvaluations, input.timeLimitSeconds].some(value => !value.trim())) return { ok: false, error: '所有优化数值都必须填写。' };
  const maxStations = Number(input.maxStations), target = Number(input.coverageTarget), evaluations = Number(input.maxEvaluations), seconds = Number(input.timeLimitSeconds);
  if (!Number.isInteger(maxStations) || maxStations < 0 || maxStations > 100) return { ok: false, error: 'K 必须是 0–100 的整数。' };
  if (!Number.isFinite(target) || target < 0 || target > 100) return { ok: false, error: '覆盖目标必须在 0–100% 之间。' };
  if (!Number.isInteger(evaluations) || evaluations < 1 || evaluations > 100000) return { ok: false, error: '评估次数必须是 1–100000 的整数。' };
  if (!Number.isFinite(seconds) || seconds <= 0 || seconds > 3600) return { ok: false, error: '时间上限必须大于 0 且不超过 3600 秒。' };
  const value: OptimizationRequest = { baselineId: input.baselineId, maxStations, coverageTarget: target / 100, maxEvaluations: evaluations, timeLimitSeconds: seconds, tolerance: 1e-9 };
  const hasSearchControls = input.strategy !== undefined || input.seed !== undefined || input.startCount !== undefined;
  if (hasSearchControls) {
    const strategy = input.strategy ?? 'legacy';
    if (strategy !== 'legacy' && strategy !== 'multistart') return { ok: false, error: '搜索策略无效。', field: 'strategy' };
    const seedText = input.seed ?? '0';
    if (!seedText.trim()) return { ok: false, error: '随机种子必须是安全范围内的整数。', field: 'seed' };
    const seed = Number(seedText);
    if (!Number.isSafeInteger(seed)) return { ok: false, error: '随机种子必须是安全范围内的整数。', field: 'seed' };
    const countText = input.startCount ?? '4';
    if (!countText.trim()) return { ok: false, error: '起点数必须是 1–16 的整数。', field: 'startCount' };
    const startCount = Number(countText);
    if (!Number.isInteger(startCount) || startCount < 1 || startCount > 16) return { ok: false, error: '起点数必须是 1–16 的整数。', field: 'startCount' };
    value.strategy = strategy; value.seed = seed; value.startCount = startCount;
  }
  return { ok: true, value };
}

export function gridCellBounds(index: number, stepM: number, extentM: number): [number, number] {
  return [Math.min(index * stepM, extentM), Math.min((index + 1) * stepM, extentM)];
}

export function gridCellPixelBounds(index: number, stepM: number, extentM: number, pixelsPerM: number): [number, number] {
  const [start, end] = gridCellBounds(index, stepM, extentM);
  return [Math.round(start * pixelsPerM), Math.round(end * pixelsPerM)];
}
