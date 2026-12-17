import { useEffect, useRef } from 'react';
import { heatmapLegendStops, interpolateHeatColor } from './heatmap';
import { gridCellPixelBounds } from './optimizationWorkflow';
import type { SimulationResult } from './types';

export type ComparisonMetric = 'rxDbm' | 'sinrDb' | 'rateUpperBoundBps';
const specs: Record<ComparisonMetric, { label: string; min: number; max: number; unit: string; value: (point: SimulationResult['points'][number]) => number | null }> = {
  rxDbm: { label: '接收功率', min: -110, max: -40, unit: 'dBm', value: point => point.rxDbm },
  sinrDb: { label: 'SINR', min: -10, max: 30, unit: 'dB', value: point => point.sinrDb },
  rateUpperBoundBps: { label: '速率上界', min: 0, max: 200e6, unit: 'Mbps', value: point => point.rateUpperBoundBps },
};

export function OptimizationMap({ title, result, widthM, heightM, metric }: { title: string; result: SimulationResult; widthM: number; heightM: number; metric: ComparisonMetric }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    const context = canvas?.getContext('2d', { alpha: false });
    if (!canvas || !context) return;
    const { columns, rows, stepM } = result.grid;
    const cellCount = Math.max(columns * rows, 1);
    const pixelsPerCell = Math.min(8, Math.sqrt(2_000_000 / cellCount));
    const pixelsPerM = pixelsPerCell / stepM;
    canvas.width = Math.max(1, Math.round(widthM * pixelsPerM));
    canvas.height = Math.max(1, Math.round(heightM * pixelsPerM));
    context.fillStyle = '#e5e7eb'; context.fillRect(0, 0, canvas.width, canvas.height);
    const xValues = [...new Set(result.points.map(point => point.xM))].sort((a, b) => a - b);
    const yValues = [...new Set(result.points.map(point => point.yM))].sort((a, b) => a - b);
    const xIndex = new Map(xValues.map((value, index) => [value, index]));
    const yIndex = new Map(yValues.map((value, index) => [value, index]));
    const spec = specs[metric];
    const image = context.createImageData(canvas.width, canvas.height);
    for (const point of result.points) {
      const col = xIndex.get(point.xM) ?? 0, row = yIndex.get(point.yM) ?? 0;
      const [x0, x1] = gridCellPixelBounds(col, stepM, widthM, pixelsPerM);
      const [y0, y1] = gridCellPixelBounds(row, stepM, heightM, pixelsPerM);
      const color = !point.valid ? '#9ca3af' : spec.value(point) == null ? '#e5e7eb' : interpolateHeatColor((Number(spec.value(point)) - spec.min) / (spec.max - spec.min));
      const red = Number.parseInt(color.slice(1, 3), 16), green = Number.parseInt(color.slice(3, 5), 16), blue = Number.parseInt(color.slice(5, 7), 16);
      const top = canvas.height - y1, bottom = canvas.height - y0;
      for (let py = top; py < bottom; py += 1) for (let px = x0; px < x1; px += 1) {
        const offset = (py * canvas.width + px) * 4;
        image.data[offset] = red; image.data[offset + 1] = green; image.data[offset + 2] = blue; image.data[offset + 3] = 255;
      }
    }
    context.putImageData(image, 0, 0);
  }, [result, widthM, heightM, metric]);
  const spec = specs[metric];
  return <figure className="optimization-map" aria-label={`${title}真实${spec.label}网格`}>
    <figcaption><strong>{title}</strong><span>{spec.label} · {spec.min}–{metric === 'rateUpperBoundBps' ? '200' : spec.max} {spec.unit}</span></figcaption>
    <canvas ref={ref} role="img" aria-label={`${title}真实${spec.label}网格，东向右、北向上`} style={{ aspectRatio: `${widthM} / ${heightM}` }} />
    <div className="comparison-axis"><span>北 ↑ Y+ · 场景 {heightM} m</span><span>东 → X+ · 场景 {widthM} m</span></div>
    <div className="comparison-gradient" style={{ background: `linear-gradient(90deg in srgb, ${heatmapLegendStops.map(stop => `${stop.color} ${stop.position}`).join(', ')})` }}/>
    <div className="comparison-legend-values"><span>{spec.min} {spec.unit}</span><span>{metric === 'rateUpperBoundBps' ? '200 Mbps' : `${spec.max} ${spec.unit}`}</span></div>
    <div className="comparison-mask"><span><i/>室内排除</span><span><i className="undefined"/>无定义值</span></div>
  </figure>;
}
