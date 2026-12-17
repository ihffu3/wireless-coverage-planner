import type { Experiment } from './types';

export type ExperimentScope = 'project' | 'all';
export type ExperimentKindFilter = 'all' | Experiment['kind'];

export function filterExperiments(
  records: Experiment[],
  projectId: string,
  scope: ExperimentScope,
  kind: ExperimentKindFilter,
): Experiment[] {
  return records
    .filter(record => scope === 'all' || record.projectId === projectId)
    .filter(record => kind === 'all' || record.kind === kind)
    .slice()
    .sort((left, right) => {
      const leftTime = Date.parse(left.createdAt);
      const rightTime = Date.parse(right.createdAt);
      if (!Number.isFinite(leftTime)) return Number.isFinite(rightTime) ? 1 : 0;
      if (!Number.isFinite(rightTime)) return -1;
      return rightTime - leftTime;
    });
}

export function formatMetric(value: number | null, unit = '', digits = 2): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const formatted = value !== 0 && Math.abs(value) < 10 ** -digits
    ? value.toExponential()
    : value.toLocaleString('zh-CN', { maximumFractionDigits: digits });
  return `${formatted}${unit}`;
}

export function formatPercent(value: number | null): string {
  return value == null || !Number.isFinite(value) ? '—' : `${formatMetric(value * 100, '', 1)}%`;
}

export function formatExperimentTime(value: string): string {
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp)) return value || '—';
  return new Date(timestamp).toLocaleString('zh-CN', { hour12: false });
}

export function experimentKindLabel(kind: Experiment['kind']): string {
  return kind === 'optimization' ? '部署优化' : '覆盖仿真';
}
