import { describe, expect, it } from 'vitest';
import { diagnosticColor, diagnosticLabel, diagnosticSpecs } from './diagnosticPresentation';

describe('stored threshold diagnostic presentation', () => {
  it('shows old missing fields explicitly without deriving classes', () => {
    expect(diagnosticLabel(undefined)).toBe('历史结果未提供');
    expect(diagnosticColor(undefined)).toBe('#e5e7eb');
  });
  it('gives every stored class its own label and categorical color', () => {
    expect(Object.keys(diagnosticSpecs)).toEqual(['covered', 'rx-only-fail', 'sinr-only-fail', 'both-fail', 'no-stations', 'masked']);
    expect(new Set(Object.values(diagnosticSpecs).map(value => value.color)).size).toBe(6);
    expect(diagnosticLabel('rx-only-fail')).toBe('接收功率未达标');
    expect(diagnosticLabel('sinr-only-fail')).toBe('SINR未达标');
    expect(diagnosticLabel('no-stations')).toBe('无启用站');
  });
});
