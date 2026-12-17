import { describe, expect, it } from 'vitest';
import { interpolateHeatColor, heatmapLegendStops } from './heatmap';

describe('frozen heatmap colors', () => {
  it('uses the five exact frozen colors at their normalized positions', () => {
    expect([0, 0.25, 0.5, 0.75, 1].map(interpolateHeatColor)).toEqual(heatmapLegendStops.map(stop => stop.color));
  });

  it('clamps out-of-range values and linearly interpolates sRGB channels', () => {
    expect(interpolateHeatColor(-0.2)).toBe('#440154');
    expect(interpolateHeatColor(1.2)).toBe('#fde725');
    expect(interpolateHeatColor(0.125)).toBe('#402a70');
  });
});
