import { describe, expect, it } from 'vitest';
import type { Experiment } from './types';
import { filterExperiments, formatMetric, formatPercent } from './experimentPresentation';

const experiment = (id: string, projectId: string, kind: Experiment['kind'], createdAt: string): Experiment => ({
  id, projectId, kind, createdAt, inputHash: `input-${id}`, commonInputHash: `common-${id}`,
  inputSnapshot: { id: projectId, name: projectId } as Experiment['inputSnapshot'],
  seed: 0, softwareVersion: '1.0.0', modelVersion: 'engineering-v1', status: 'succeeded',
  summary: { status: 'no-stations', coverageRatio: null, validAreaM2: 0, coveredAreaM2: 0,
    validPointCount: 0, rxP10Dbm: null, sinrP10Db: null, rateP50Bps: null, stationCount: 0, totalPowerMw: 0 },
});

describe('experiment presentation helpers', () => {
  const records = [
    experiment('a', 'project-1', 'simulation', '2026-01-01T00:00:00Z'),
    experiment('b', 'project-2', 'optimization', '2026-01-03T00:00:00Z'),
    experiment('c', 'project-1', 'optimization', '2026-01-02T00:00:00Z'),
  ];

  it('filters by project scope and experiment kind, newest first', () => {
    expect(filterExperiments(records, 'project-1', 'project', 'all').map(item => item.id)).toEqual(['c', 'a']);
    expect(filterExperiments(records, 'project-1', 'all', 'optimization').map(item => item.id)).toEqual(['b', 'c']);
  });

  it('keeps null metrics distinct from real zero values', () => {
    expect(formatMetric(null, ' dB')).toBe('—');
    expect(formatMetric(0, ' dB')).toBe('0 dB');
    expect(formatPercent(null)).toBe('—');
    expect(formatPercent(0)).toBe('0%');
    expect(formatMetric(1e-9)).toBe('1e-9');
  });
});
