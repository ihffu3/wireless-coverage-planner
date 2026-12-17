import type { AnalysisGroup, AnalysisGroupRequest, AnalysisGroupSummary, CalibrationRecord, CalibrationRequest, CalibrationSummary, Example, Experiment, ExperimentSummaryPage, ExperimentSummaryQuery, HelpDocument, HelpPage, Job, Measurement, OptimizationRequest, OptimizationResult, Project, SimulationResult } from './types';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, { ...init, headers: { 'Content-Type': 'application/json', ...init?.headers } });
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try { const body = await response.json(); message = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body); } catch { /* keep status */ }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}

async function exportExperiment(id: string, format: 'json' | 'csv' | 'png' | 'html'): Promise<{ blob: Blob; filename: string }> {
  const response = await fetch(`/api/experiments/${encodeURIComponent(id)}/export?format=${format}`);
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try { const body = await response.json(); message = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body); } catch { /* retain HTTP status */ }
    throw new Error(message);
  }
  const disposition = response.headers.get('Content-Disposition') ?? '';
  const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const plainName = disposition.match(/filename="?([^";]+)"?/i)?.[1];
  let filename = `${id}.${format}`;
  try { if (encodedName) filename = decodeURIComponent(encodedName); else if (plainName) filename = plainName; } catch { filename = plainName ?? filename; }
  return { blob: await response.blob(), filename };
}

export const api = {
  experimentSummaries: (query: ExperimentSummaryQuery = {}, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) if (value !== undefined) params.set(key, String(value));
    return request<ExperimentSummaryPage>(`/experiment-summaries?${params}`, { signal });
  },
  examples: () => request<Example[]>('/examples'),
  example: (id: string) => request<Project>(`/examples/${encodeURIComponent(id)}`),
  projects: () => request<Project[]>('/projects'),
  project: (id: string) => request<Project>(`/projects/${encodeURIComponent(id)}`),
  save: (project: Project) => project.id ? request<Project>(`/projects/${encodeURIComponent(project.id)}`, { method: 'PUT', body: JSON.stringify(project) }) : request<Project>('/projects', { method: 'POST', body: JSON.stringify(project) }),
  create: (project: Omit<Project, 'id' | 'revision' | 'createdAt' | 'updatedAt'>) => request<Project>('/projects', { method: 'POST', body: JSON.stringify(project) }),
  importProject: (project: unknown) => request<Project>('/projects/import', { method: 'POST', body: JSON.stringify(project) }),
  exportProject: (id: string) => request<Project>(`/projects/${encodeURIComponent(id)}/export`),
  submit: (project: Project, signal?: AbortSignal) => request<{ jobId: string }>('/simulations', { method: 'POST', body: JSON.stringify({ project }), signal }),
  submitOptimization: (settings: OptimizationRequest) => request<{ jobId: string }>('/optimizations', { method: 'POST', body: JSON.stringify(settings) }),
  job: (id: string, signal?: AbortSignal) => request<Job>(`/jobs/${encodeURIComponent(id)}`, { signal }),
  cancel: (id: string, signal?: AbortSignal) => request<Job>(`/jobs/${encodeURIComponent(id)}/cancel`, { method: 'POST', signal }),
  result: (id: string, signal?: AbortSignal) => request<SimulationResult>(`/experiments/${encodeURIComponent(id)}/result`, { signal }),
  experimentResult: (id: string, signal?: AbortSignal) => request<SimulationResult | OptimizationResult>(`/experiments/${encodeURIComponent(id)}/result`, { signal }),
  experiment: (id: string, signal?: AbortSignal) => request<Experiment>(`/experiments/${encodeURIComponent(id)}`, { signal }),
  experiments: () => request<Experiment[]>('/experiments'),
  optimizationResult: (id: string, signal?: AbortSignal) => request<OptimizationResult>(`/experiments/${encodeURIComponent(id)}/result`, { signal }),
  exportExperiment,
  createAnalysisGroup: (payload: AnalysisGroupRequest, signal?: AbortSignal) => request<AnalysisGroup>('/analysis-groups', { method: 'POST', body: JSON.stringify(payload), signal }),
  analysisGroups: () => request<AnalysisGroupSummary[]>('/analysis-groups'),
  analysisGroup: (id: string) => request<AnalysisGroup>(`/analysis-groups/${encodeURIComponent(id)}`),
  importMeasurements: (payload: { project: Project; csv: string }, signal?: AbortSignal) => request<{ measurements: Measurement[]; rowCount: number }>('/calibrations/import', { method: 'POST', body: JSON.stringify(payload), signal }),
  previewCalibration: (payload: CalibrationRequest, signal?: AbortSignal) => request<CalibrationRecord>('/calibrations/preview', { method: 'POST', body: JSON.stringify(payload), signal }),
  calibrations: () => request<CalibrationSummary[]>('/calibrations'),
  calibration: (id: string) => request<CalibrationRecord>(`/calibrations/${encodeURIComponent(id)}`),
  verifyCalibration: (id: string, project: Project, signal?: AbortSignal) => request<{ matches: boolean; inputHash: string; expectedInputHash: string }>(`/calibrations/${encodeURIComponent(id)}/verify`, { method: 'POST', body: JSON.stringify({ project }), signal }),
  help: (page: HelpPage) => request<HelpDocument>(`/help/${page}`),
};
