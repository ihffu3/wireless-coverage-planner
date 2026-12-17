const colors = ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725'] as const;
export const heatmapLegendStops = colors.map((color, index) => ({ color, position: `${index * 25}%` }));

function channels(color: string): [number, number, number] {
  return [1, 3, 5].map(offset => Number.parseInt(color.slice(offset, offset + 2), 16)) as [number, number, number];
}

export function interpolateHeatColor(t: number): string {
  const normalized = Math.max(0, Math.min(1, t));
  const scaled = normalized * (colors.length - 1), lower = Math.floor(scaled), upper = Math.min(colors.length - 1, lower + 1), blend = scaled - lower;
  const a = channels(colors[lower]), b = channels(colors[upper]);
  return `#${a.map((channel, index) => Math.round(channel + (b[index] - channel) * blend).toString(16).padStart(2, '0')).join('')}`;
}
