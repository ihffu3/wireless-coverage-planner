import { describe, expect, it } from 'vitest';
import type { Project } from './types';
import { createEntity, copyEntity, deleteEntity, parsePowerLevels, placementError } from './sceneEditor';

const project: Project = {
  id: 'test-project', name: '园区', schemaVersion: 1, revision: 0, createdAt: '', updatedAt: '',
  scene: { widthM: 100, heightM: 80, buildings: [{ id: 'building-1', name: '楼', x: 50, y: 40, baseZ: 0, widthM: 30, depthM: 20, heightM: 20, yawDeg: 0, obstructionLossDb: 12 }],
    stations: [{ id: 'shared', name: '基站', x: 10, y: 10, z: 12, enabled: true, txPowerDbm: 20, feederLossDb: 0, antenna: { kind: 'omni', gainDbi: 2, azimuthDeg: 0, downtiltDeg: 0, hpbwHDeg: 360, hpbwVDeg: 180, maxAttenuationDb: 0 } }], candidates: [] },
  radioConfig: { frequencyHz: 2.4e9, bandwidthHz: 20e6, noiseFigureDb: 7, receiverGainDbi: 0, gridStepM: 5, receiverHeightM: 1.5, rxThresholdDbm: -95, sinrThresholdDb: 5, model: 'log-distance', pathLossExponent: 2.7, referenceDistanceM: 1 },
};

describe('scene editing operations', () => {
  it('rejects empty power-tier tokens and lists longer than the contract limit', () => {
    expect(parsePowerLevels('10,')).toMatchObject({ values: null });
    expect(parsePowerLevels(Array.from({ length: 21 }, (_, index) => String(index)).join(','))).toMatchObject({ values: null });
    expect(parsePowerLevels('-30, 20, 60')).toMatchObject({ values: [-30, 20, 60], error: null });
  });
  it('creates a building at an in-bounds free location', () => {
    const next = createEntity(project, 'building', () => 'building-2');
    expect(next.id).toBe('building-2');
    if (next.kind !== 'building') throw new Error('expected a building');
    const withNewBuilding = { ...project, scene: { ...project.scene, buildings: [...project.scene.buildings, next] } };
    expect(placementError(withNewBuilding, { kind: 'building', id: next.id }, next.x, next.y, next.baseZ)).toBeNull();
    expect(next).not.toMatchObject({ x: 50, y: 40 });
  });

  it('copies an entity with a fresh id and no shared mutable fields', () => {
    const source = project.scene.stations[0];
    const copy = copyEntity(project, { kind: 'station', id: source.id }, () => 'station-copy');
    expect(copy?.id).toBe('station-copy');
    expect(copy?.x === source.x && copy?.y === source.y).toBe(false);
    if (copy?.kind === 'station') copy.antenna.azimuthDeg = 45;
    expect(source.antenna.azimuthDeg).toBe(0);
  });

  it('deletes by object type when station and candidate IDs are shared', () => {
    const withCandidate: Project = { ...project, scene: { ...project.scene, candidates: [{ id: 'shared', name: '候选', x: 10, y: 10, z: 12, allowedPowerDbm: [20], cost: 1 }] } };
    const next = deleteEntity(withCandidate, { kind: 'candidate', id: 'shared' });
    expect(next.scene.candidates).toHaveLength(0);
    expect(next.scene.stations).toHaveLength(1);
  });

  it('rejects a station inside a building or beyond the scene', () => {
    expect(placementError(project, { kind: 'station', id: 'shared' }, 50, 40, 10)).toMatch(/楼内/);
    expect(placementError(project, { kind: 'station', id: 'shared' }, -1, 10, 12)).toMatch(/边界/);
  });
  it('allows coincident station points because no inter-station spacing is contracted', () => {
    expect(placementError(project, { kind: 'station', id: 'new-station' }, 10, 10, 12)).toBeNull();
  });
  it('copies building height and base elevation and keeps the copied volume legal', () => {
    const elevated: Project = { ...project, scene: { ...project.scene, buildings: [{ ...project.scene.buildings[0], baseZ: 8, heightM: 37 }] } };
    const copy = copyEntity(elevated, { kind: 'building', id: 'building-1' }, () => 'building-2');
    expect(copy?.kind).toBe('building');
    if (copy?.kind !== 'building') throw new Error('expected building');
    expect(copy).toMatchObject({ baseZ: 8, heightM: 37, widthM: 30, depthM: 20 });
    const withCopy = { ...elevated, scene: { ...elevated.scene, buildings: [...elevated.scene.buildings, copy] } };
    expect(placementError(withCopy, { kind: 'building', id: copy.id }, copy.x, copy.y, copy.baseZ)).toBeNull();
  });
  it('does not create a building around an existing candidate antenna inside its volume', () => {
    const occupied: Project = { ...project, scene: { ...project.scene, buildings: [], candidates: [{ id: 'c1', name: '候选', x: 6, y: 6, z: 8, allowedPowerDbm: [10], cost: 1 }] } };
    const next = createEntity(occupied, 'building', () => 'b-new');
    if (next.kind !== 'building') throw new Error('expected building');
    const left = next.x - next.widthM / 2, right = next.x + next.widthM / 2;
    const bottom = next.y - next.depthM / 2, top = next.y + next.depthM / 2;
    expect(next.baseZ < 8 && next.baseZ + next.heightM > 8 && 6 > left && 6 < right && 6 > bottom && 6 < top).toBe(false);
  });
});
