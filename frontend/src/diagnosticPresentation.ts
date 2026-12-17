import type { CoverageClass } from './types';

export const diagnosticSpecs: Record<CoverageClass, { label: string; color: string }> = {
  covered: { label: '覆盖', color: '#16a34a' },
  'rx-only-fail': { label: '接收功率未达标', color: '#2563eb' },
  'sinr-only-fail': { label: 'SINR未达标', color: '#d97706' },
  'both-fail': { label: '两项均未达标', color: '#dc2626' },
  'no-stations': { label: '无启用站', color: '#64748b' },
  masked: { label: '建筑掩膜', color: '#9ca3af' },
};

export function diagnosticLabel(value: CoverageClass | undefined): string {
  return value ? diagnosticSpecs[value]?.label ?? '历史结果未提供' : '历史结果未提供';
}

export function diagnosticColor(value: CoverageClass | undefined): string {
  return value ? diagnosticSpecs[value]?.color ?? '#e5e7eb' : '#e5e7eb';
}
