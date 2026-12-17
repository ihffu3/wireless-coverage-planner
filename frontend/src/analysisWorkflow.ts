import { sameSimulationInputs } from './optimizationWorkflow';
import type { AnalysisGroup, AnalysisThresholds, CalibrationRecord, Experiment, Job, Measurement, Project, SimulationResult } from './types';

export type AnalysisKind = 'convergence' | 'height';
export type ParseResult<T> = { ok: true; values: T } | { ok: false; error: string; field?: number };

function strictNumber(raw: string): number | null {
  if (raw.trim() === '') return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

function parseLevels(rawValues: string[], min: number, max: number): ParseResult<number[]> {
  if (rawValues.length < 2 || rawValues.length > 8) return { ok: false, error: '请输入 2–8 个不同档位。' };
  const values: number[] = [];
  for (let index = 0; index < rawValues.length; index += 1) {
    const value = strictNumber(rawValues[index]);
    if (value == null || value < min || value > max) return { ok: false, error: `第 ${index + 1} 档必须是 ${min}–${max} 范围内的有限数。`, field: index };
    if (values.includes(value)) return { ok: false, error: '档位不能重复。', field: index };
    values.push(value);
  }
  return { ok: true, values };
}

export function gridPointCount(project: Project, stepM: number): number {
  if (!Number.isFinite(stepM) || stepM <= 0) return Infinity;
  return Math.ceil(project.scene.widthM / stepM) * Math.ceil(project.scene.heightM / stepM);
}

export function parseConvergenceSteps(rawValues: string[], project: Project): ParseResult<number[]> {
  const parsed = parseLevels(rawValues, 0.5, 500);
  if (!parsed.ok) return parsed;
  for (let index = 1; index < parsed.values.length; index += 1) {
    if (parsed.values[index] >= parsed.values[index - 1]) {
      return { ok: false, error: '网格步长必须严格递减。', field: index };
    }
  }
  const tooLarge = parsed.values.findIndex(step => gridPointCount(project, step) > 100_000);
  if (tooLarge >= 0) return { ok: false, error: '该网格超过 100000 个点，请增大步长。', field: tooLarge };
  return parsed;
}

export function parseHeightLevels(rawValues: string[], _project: Project): ParseResult<number[]> {
  return parseLevels(rawValues, 0, 500);
}

export function prepareLayerProject(project: Project, kind: AnalysisKind, value: number): Project {
  const snapshot = structuredClone(project);
  if (kind === 'convergence') snapshot.radioConfig.gridStepM = value;
  else snapshot.radioConfig.receiverHeightM = value;
  return snapshot;
}

export function parseAnalysisThresholds(raw: { coverageDifferencePp: string; validAreaDifferenceRatio: string }): ParseResult<AnalysisThresholds> {
  const coverageDifferencePp = strictNumber(raw.coverageDifferencePp);
  const validAreaDifferenceRatio = strictNumber(raw.validAreaDifferenceRatio);
  if (coverageDifferencePp == null || coverageDifferencePp < 0 || coverageDifferencePp > 100) {
    return { ok: false, error: '覆盖率差门限必须在 0–100 个百分点之间。', field: 0 };
  }
  if (validAreaDifferenceRatio == null || validAreaDifferenceRatio < 0 || validAreaDifferenceRatio > 1) {
    return { ok: false, error: '有效面积相对差门限必须在 0–1 之间。', field: 1 };
  }
  return { ok: true, values: { coverageDifferencePp, validAreaDifferenceRatio } };
}

export type ParsedMeasurementFile = { format: 'csv'; csv: string } | { format: 'json'; measurements: Measurement[] };

function utf8ByteLength(value: string): number {
  return new TextEncoder().encode(value).length;
}

function countCsvRecords(value: string): number {
  let records = 0;
  let quoted = false;
  for (let index = 0; index < value.length; index += 1) {
    const character = value[index];
    if (character === '"') {
      if (quoted && value[index + 1] === '"') index += 1;
      else quoted = !quoted;
    } else if (!quoted && (character === '\n' || character === '\r')) {
      records += 1;
      if (character === '\r' && value[index + 1] === '\n') index += 1;
    }
  }
  if (quoted) throw new Error('CSV 引号未闭合。');
  if (value.length > 0 && !/[\r\n]$/.test(value)) records += 1;
  return records;
}

export function parseMeasurementFile(fileName: string, contents: string, byteLength = utf8ByteLength(contents)): ParseResult<ParsedMeasurementFile> {
  if (byteLength > 2 * 1024 * 1024) return { ok: false, error: '文件不能超过 2 MiB。' };
  const format = fileName.toLowerCase().endsWith('.csv') ? 'csv' : fileName.toLowerCase().endsWith('.json') ? 'json' : null;
  if (!format) return { ok: false, error: '请选择 CSV 或 JSON 文件。' };
  try {
    if (format === 'csv') {
      if (countCsvRecords(contents) > 10_001) return { ok: false, error: 'CSV 最多包含 10000 行观测数据。' };
      return { ok: true, values: { format, csv: contents } };
    }
    const parsed: unknown = JSON.parse(contents.replace(/^\uFEFF/, ''));
    if (!Array.isArray(parsed) || parsed.length > 10_000 || parsed.some(row => !row || typeof row !== 'object' || Array.isArray(row))) {
      return { ok: false, error: 'JSON 必须是最多 10000 条观测对象组成的数组。' };
    }
    return { ok: true, values: { format, measurements: parsed as Measurement[] } };
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : '文件无法解析。' };
  }
}

export function parseCalibrationOptions(raw: { seed: string; validationFraction: string }): ParseResult<{ seed: number; validationFraction: number }> {
  const seedText = raw.seed.trim();
  if (!/^[+-]?\d+$/.test(seedText)) return { ok: false, error: '随机种子必须是安全整数。', field: 0 };
  const seed = Number(seedText);
  if (!Number.isSafeInteger(seed)) return { ok: false, error: '随机种子必须是安全整数。', field: 0 };
  const validationFraction = strictNumber(raw.validationFraction);
  if (validationFraction == null || validationFraction <= 0 || validationFraction > 0.5) {
    return { ok: false, error: '验证比例必须大于 0 且不超过 0.5。', field: 1 };
  }
  return { ok: true, values: { seed, validationFraction } };
}

export type CalibrationLike = Pick<CalibrationRecord, 'calibrationId' | 'projectSnapshot' | 'fit'>;
export type ApplyCalibrationGate = {
  currentProject: Project;
  currentSessionKey: string;
  recordSessionKey: string;
  hasPendingDraft: boolean;
  busy: boolean;
  record: CalibrationLike;
};

export function canApplyCalibration(input: ApplyCalibrationGate): { allowed: boolean; reason?: string } {
  if (input.busy) return { allowed: false, reason: '分析正在运行，请等待结束。' };
  if (input.hasPendingDraft) return { allowed: false, reason: '请先保存或撤销未提交的表单值。' };
  if (!input.currentSessionKey || input.currentSessionKey !== input.recordSessionKey) {
    return { allowed: false, reason: '校准预览属于其他工程会话，请重新预览。' };
  }
  if (!sameSimulationInputs(input.currentProject, input.record.projectSnapshot)) {
    return { allowed: false, reason: '工程输入已变化，请重新预览校准。' };
  }
  return { allowed: true };
}

export type LayerResult = { value: number; project: Project; experiment: Experiment; result: SimulationResult };
export type AnalysisApi = {
  submit(project: Project, signal?: AbortSignal): Promise<{ jobId: string }>;
  job(id: string, signal?: AbortSignal): Promise<Job>;
  cancel(id: string): Promise<Job>;
  experiment(id: string, signal?: AbortSignal): Promise<Experiment>;
  result(id: string, signal?: AbortSignal): Promise<SimulationResult>;
  createAnalysisGroup(payload: { kind: AnalysisKind; experimentIds: string[]; thresholds?: AnalysisThresholds }, signal?: AbortSignal): Promise<AnalysisGroup>;
};

export class AnalysisRunError extends Error {
  constructor(message: string, readonly partialLayers: LayerResult[] = [], readonly groupStatusUnknown = false) { super(message); this.name = 'AnalysisRunError'; }
}

function abortError() { return new DOMException('分析已取消。', 'AbortError'); }
function assertNotAborted(signal?: AbortSignal) { if (signal?.aborted) throw abortError(); }
function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(abortError());
    const timer = setTimeout(() => { signal?.removeEventListener('abort', onAbort); resolve(); }, ms);
    const onAbort = () => { clearTimeout(timer); reject(abortError()); };
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

export async function runLayerAnalysis(options: {
  kind: AnalysisKind; project: Project; levels: number[]; thresholds: AnalysisThresholds;
  api: AnalysisApi; signal: AbortSignal; onLayer?: (value: number, status: 'running' | 'complete') => void;
  timeoutMs?: number; pollIntervalMs?: number;
}): Promise<{ layers: LayerResult[]; group: AnalysisGroup }> {
  const { kind, api } = options;
  const snapshot = structuredClone(options.project);
  const levels = [...options.levels];
  const started = Date.now();
  const timeoutMs = options.timeoutMs ?? 120_000;
  const pollIntervalMs = options.pollIntervalMs ?? 500;
  const layers: LayerResult[] = [];
  let activeJobId: string | null = null;
  let groupCreationStarted = false;
  let requestStage: 'preparing' | 'submitting' | 'polling' | 'reading' | 'group' = 'preparing';
  let timedOut = false;
  const runController = new AbortController();
  const signal = runController.signal;
  const forwardAbort = () => runController.abort();
  if (options.signal.aborted) runController.abort();
  else options.signal.addEventListener('abort', forwardAbort, { once: true });
  const timeout = setTimeout(() => { timedOut = true; runController.abort(); }, timeoutMs);
  try {
    for (const value of levels) {
      assertNotAborted(signal);
      if (Date.now() - started > timeoutMs) throw new AnalysisRunError('分析超时，尚未创建分组。', layers);
      const layerProject = prepareLayerProject(snapshot, kind, value);
      options.onLayer?.(value, 'running');
      requestStage = 'submitting';
      const submitted = await api.submit(layerProject, signal);
      activeJobId = submitted.jobId;
      requestStage = 'polling';
      let job: Job;
      for (;;) {
        assertNotAborted(signal);
        if (Date.now() - started > timeoutMs) throw new AnalysisRunError('分析轮询超时，尚未创建分组。', layers);
        job = await api.job(activeJobId, signal);
        if (job.status === 'succeeded' || job.status === 'failed' || job.status === 'cancelled' || job.status === 'interrupted') break;
        await sleep(pollIntervalMs, signal);
      }
      activeJobId = null;
      if (job.status !== 'succeeded' || !job.experimentId) {
        throw new AnalysisRunError(job.error || `档位 ${value} 计算未成功（${job.status}）。`, layers);
      }
      requestStage = 'reading';
      const experiment = await api.experiment(job.experimentId, signal);
      if (experiment.status !== 'succeeded' || experiment.kind !== 'simulation') {
        throw new AnalysisRunError(`档位 ${value} 未返回成功仿真实验。`, layers);
      }
      const result = await api.result(job.experimentId, signal);
      layers.push({ value, project: layerProject, experiment, result });
      options.onLayer?.(value, 'complete');
    }
    assertNotAborted(signal);
    if (Date.now() - started > timeoutMs) throw new AnalysisRunError('分析结果已完成但总时限已到，未创建分组。', layers);
    requestStage = 'group';
    groupCreationStarted = true;
    const group = await api.createAnalysisGroup({ kind, experimentIds: layers.map(layer => layer.experiment.id), thresholds: options.thresholds }, signal);
    return { layers, group };
  } catch (error) {
    if (activeJobId) {
      try { await api.cancel(activeJobId); } catch { /* preserve the originating failure */ }
    }
    if (error instanceof AnalysisRunError) throw error;
    if (groupCreationStarted) throw new AnalysisRunError('分析组请求失败，保存状态待核实；请检查已保存分析组，暂不能宣称收敛。', layers, true);
    if (timedOut && requestStage === 'submitting') throw new AnalysisRunError('仿真提交请求超时，任务状态未知；请检查实验列表，未确认任务前不要重复提交。', layers);
    if (timedOut) throw new AnalysisRunError('分析超时；未创建分析组。', layers);
    if (signal.aborted || (error instanceof DOMException && error.name === 'AbortError')) {
      throw new AnalysisRunError('分析已取消；已完成的实验仍保留，但未创建分析分组。', layers);
    }
    throw new AnalysisRunError(error instanceof Error ? error.message : '分析失败。未创建分析分组。', layers);
  } finally {
    clearTimeout(timeout);
    options.signal.removeEventListener('abort', forwardAbort);
  }
}
