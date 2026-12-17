import { describe, expect, it } from 'vitest';
import { toThree, fromThree, yawToThree } from './coordinates';
import { Vector3 } from 'three';
import { isFiniteWithinRange, validateProject } from './validation';
import type { Project } from './types';

const project: Project = {
  id: 'campus', name: '校园', schemaVersion: 1, revision: 0,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
  scene: { widthM: 100, heightM: 80, buildings: [], stations: [{
    id: 's1', name: '基站1', x: 50, y: 40, z: 12, enabled: true,
    txPowerDbm: 20, feederLossDb: 0,
    antenna: { kind: 'omni', gainDbi: 2, azimuthDeg: 0, downtiltDeg: 0,
      hpbwHDeg: 360, hpbwVDeg: 180, maxAttenuationDb: 0 },
  }], candidates: [] },
  radioConfig: { frequencyHz: 2.4e9, bandwidthHz: 20e6, noiseFigureDb: 7,
    receiverGainDbi: 0, gridStepM: 5, receiverHeightM: 1.5, rxThresholdDbm: -95,
    sinrThresholdDb: 5, model: 'log-distance', pathLossExponent: 2.7, referenceDistanceM: 1 },
};

describe('business coordinates', () => {
  it('maps east/north/up into Three east/up/south and round-trips', () => {
    expect(toThree({ x: 2, y: 5, z: 7 })).toEqual({ x: 2, y: 7, z: -5 });
    expect(fromThree(toThree({ x: 2, y: 5, z: 7 }))).toEqual({ x: 2, y: 5, z: 7 });
  });
  it('turns a non-square building CCW toward business north', () => {
    const localEast = new Vector3(1, 0, 0).applyAxisAngle(new Vector3(0, 1, 0), yawToThree(45) * Math.PI / 180);
    const businessDirection = fromThree(localEast);
    expect(businessDirection.x).toBeCloseTo(Math.SQRT1_2);
    expect(businessDirection.y).toBeCloseTo(Math.SQRT1_2);
  });
});

describe('project validation', () => {
  it('accepts only finite values inside an inclusive numeric range', () => {
    expect(isFiniteWithinRange(60, -30, 60)).toBe(true);
    expect(isFiniteWithinRange(60.1, -30, 60)).toBe(false);
    expect(isFiniteWithinRange(Number.NaN, -30, 60)).toBe(false);
  });
  it('accepts an in-bounds station and valid radio configuration', () => {
    expect(validateProject(project)).toEqual([]);
  });
  it('rejects station power outside the frozen contract range', () => {
    const invalid = structuredClone(project);
    invalid.scene.stations[0].txPowerDbm = 61;
    expect(validateProject(invalid)).toContain('基站功率必须在 -30 至 60 dBm 之间');
  });
  it('rejects buildings extending beyond the scene boundary', () => {
    const invalid = structuredClone(project);
    invalid.scene.buildings.push({ id: 'b1', name: '教学楼', x: 4, y: 4, baseZ: 0,
      widthM: 10, depthM: 10, heightM: 12, yawDeg: 0, obstructionLossDb: 10 });
    expect(validateProject(invalid)).toContain('建筑必须完整位于场景边界内');
  });
  it('rejects invalid antenna and feeder-loss values before save or run', () => {
    const invalid = structuredClone(project);
    invalid.scene.stations[0].antenna.gainDbi = 41;
    invalid.scene.stations[0].feederLossDb = 101;
    expect(validateProject(invalid)).toContain('天线增益必须在 -30 至 40 dBi 之间');
    expect(validateProject(invalid)).toContain('馈线损耗必须在 0 至 100 dB 之间');
  });
  it('rejects candidate points inside building volume', () => {
    const invalid = structuredClone(project);
    invalid.scene.buildings.push({ id: 'b2', name: '楼', x: 50, y: 40, baseZ: 0, widthM: 20, depthM: 20, heightM: 20, yawDeg: 0, obstructionLossDb: 10 });
    invalid.scene.candidates.push({ id: 'c2', name: '候选', x: 50, y: 40, z: 10, allowedPowerDbm: [10, 20], cost: 0 });
    expect(validateProject(invalid).some(message => message.includes('候选站点不能位于'))).toBe(true);
  });
  it('rejects the excluded 360-degree azimuth and out-of-range propagation settings', () => {
    const invalid = structuredClone(project);
    invalid.scene.stations[0].antenna.azimuthDeg = 360;
    invalid.radioConfig.receiverGainDbi = 41;
    invalid.radioConfig.pathLossExponent = 6.1;
    expect(validateProject(invalid)).toContain('天线方位角或下倾角超出有效范围');
    expect(validateProject(invalid)).toContain('接收天线增益必须在 -30 至 40 dBi 之间');
    expect(validateProject(invalid)).toContain('路径损耗指数必须在 1 至 6 之间');
  });
});
