import type { Building, Candidate, Project, Station } from './types';

export type ObjectKind = 'building' | 'station' | 'candidate';
export type ObjectSelection = { kind: ObjectKind; id: string };
export type SceneEntity = (Building & { kind: 'building' }) | (Station & { kind: 'station' }) | (Candidate & { kind: 'candidate' });
type Point = { x: number; y: number };

export function parsePowerLevels(text: string): { values: number[] | null; error: string | null } {
  const tokens = text.split(',').map(value => value.trim());
  if (text.trim() === '' || tokens.length > 20 || tokens.some(token => token === '')) return { values: null, error: '输入 1 至 20 个非空功率档位' };
  const values = tokens.map(Number);
  if (values.some(value => !Number.isFinite(value) || value < -30 || value > 60)) return { values: null, error: '功率档位必须在 -30 至 60 dBm 之间' };
  if (new Set(values).size !== values.length) return { values: null, error: '功率档位不能重复' };
  return { values, error: null };
}

function footprint(building: Building, x = building.x, y = building.y) {
  const angle = building.yawDeg * Math.PI / 180;
  const halfX = (Math.abs(Math.cos(angle) * building.widthM) + Math.abs(Math.sin(angle) * building.depthM)) / 2;
  const halfY = (Math.abs(Math.sin(angle) * building.widthM) + Math.abs(Math.cos(angle) * building.depthM)) / 2;
  return { left: x - halfX, right: x + halfX, bottom: y - halfY, top: y + halfY };
}

function overlapsBuildings(a: Building, b: Building): boolean {
  const angleA = a.yawDeg * Math.PI / 180, angleB = b.yawDeg * Math.PI / 180;
  const axes = [
    { x: Math.cos(angleA), y: Math.sin(angleA) }, { x: -Math.sin(angleA), y: Math.cos(angleA) },
    { x: Math.cos(angleB), y: Math.sin(angleB) }, { x: -Math.sin(angleB), y: Math.cos(angleB) },
  ];
  return axes.every(axis => {
    const projectRadius = (building: Building, angle: number) => building.widthM / 2 * Math.abs(axis.x * Math.cos(angle) + axis.y * Math.sin(angle)) + building.depthM / 2 * Math.abs(-axis.x * Math.sin(angle) + axis.y * Math.cos(angle));
    const delta = Math.abs((b.x - a.x) * axis.x + (b.y - a.y) * axis.y);
    return delta < projectRadius(a, angleA) + projectRadius(b, angleB) - 1e-8;
  });
}

function insideBuilding(building: Building, x: number, y: number): boolean {
  const angle = building.yawDeg * Math.PI / 180, dx = x - building.x, dy = y - building.y;
  const localX = dx * Math.cos(angle) + dy * Math.sin(angle);
  const localY = -dx * Math.sin(angle) + dy * Math.cos(angle);
  return Math.abs(localX) < building.widthM / 2 - 1e-8 && Math.abs(localY) < building.depthM / 2 - 1e-8;
}

function pointAvailable(project: Project, x: number, y: number, z: number, kind: ObjectKind, ignoreId?: string): boolean {
  const { widthM, heightM } = project.scene;
  if (x < 0 || y < 0 || x > widthM || y > heightM || z <= 0 || z > 500) return false;
  if (project.scene.buildings.some(building => insideBuilding(building, x, y) && z < building.baseZ + building.heightM - 1e-8 && z > building.baseZ + 1e-8)) return false;
  const overlapsSameType = kind === 'station'
    ? project.scene.stations.some(station => station.id !== ignoreId && Math.hypot(station.x - x, station.y - y) < 1e-6)
    : kind === 'candidate' && project.scene.candidates.some(candidate => candidate.id !== ignoreId && Math.hypot(candidate.x - x, candidate.y - y) < 1e-6);
  if (overlapsSameType) return false;
  return true;
}

type BuildingPlacement = Pick<Building, 'widthM' | 'depthM' | 'yawDeg'> & Partial<Pick<Building, 'baseZ' | 'heightM'>>;
function occupiesVolume(building: Building, point: Pick<Station | Candidate, 'x' | 'y' | 'z'>): boolean {
  return insideBuilding(building, point.x, point.y) && point.z > building.baseZ + 1e-8 && point.z < building.baseZ + building.heightM - 1e-8;
}

function findPlacement(project: Project, kind: ObjectKind, id: string, buildingSize?: BuildingPlacement, ignoreId?: string, pointHeight = 12, avoidPoint?: Point): Point {
  const step = Math.max(5, Math.min(20, Math.floor(Math.min(project.scene.widthM, project.scene.heightM) / 12)));
  const marginX = buildingSize ? Math.max(buildingSize.widthM, buildingSize.depthM) / 2 : 0;
  const maxX = project.scene.widthM - marginX, maxY = project.scene.heightM - (buildingSize ? Math.max(buildingSize.widthM, buildingSize.depthM) / 2 : 0);
  for (let y = step; y <= maxY; y += step) for (let x = step; x <= maxX; x += step) {
    if (avoidPoint && Math.hypot(avoidPoint.x - x, avoidPoint.y - y) < 1e-6) continue;
    if (buildingSize) {
      const candidate: Building = { id, name: '', x, y, baseZ: buildingSize.baseZ ?? 0, widthM: buildingSize.widthM, depthM: buildingSize.depthM, heightM: buildingSize.heightM ?? 12, yawDeg: buildingSize.yawDeg, obstructionLossDb: 0 };
      const bounds = footprint(candidate);
      if (bounds.left < 0 || bounds.right > project.scene.widthM || bounds.bottom < 0 || bounds.top > project.scene.heightM) continue;
      if (project.scene.buildings.some(existing => existing.id !== ignoreId && overlapsBuildings(candidate, existing))) continue;
      if (project.scene.stations.some(station => occupiesVolume(candidate, station)) || project.scene.candidates.some(site => occupiesVolume(candidate, site))) continue;
      return { x, y };
    }
    if (pointAvailable(project, x, y, pointHeight, kind, ignoreId)) return { x, y };
  }
  throw new Error('场景内找不到合法空位，请调整场景尺寸或先移动其他对象');
}

export function createEntity(project: Project, kind: ObjectKind, makeId: () => string): SceneEntity {
  const id = makeId();
  if (kind === 'building') {
    const dims = { widthM: 24, depthM: 18, yawDeg: 0, baseZ: 0, heightM: 12 };
    const point = findPlacement(project, kind, id, dims);
    return { kind, id, name: '新建筑', x: point.x, y: point.y, baseZ: 0, widthM: dims.widthM, depthM: dims.depthM, heightM: 12, yawDeg: 0, obstructionLossDb: 12 };
  }
  const point = findPlacement(project, kind, id, undefined, undefined, 12);
  if (kind === 'station') return { kind, id, name: '新基站', ...point, z: 12, enabled: true, txPowerDbm: 20, feederLossDb: 0, antenna: { kind: 'omni', gainDbi: 2, azimuthDeg: 0, downtiltDeg: 0, hpbwHDeg: 360, hpbwVDeg: 180, maxAttenuationDb: 30 } };
  return { kind, id, name: '新候选站点', ...point, z: 12, allowedPowerDbm: [0, 10, 20, 30, 40], cost: 1 };
}

function findEntity(project: Project, selection: ObjectSelection): Building | Station | Candidate | undefined {
  return selection.kind === 'building' ? project.scene.buildings.find(item => item.id === selection.id) : selection.kind === 'station' ? project.scene.stations.find(item => item.id === selection.id) : project.scene.candidates.find(item => item.id === selection.id);
}

export function copyEntity(project: Project, selection: ObjectSelection, makeId: () => string): SceneEntity | null {
  const source = findEntity(project, selection);
  if (!source) return null;
  const id = makeId();
  if (selection.kind === 'building') {
    const original = source as Building;
    const point = findPlacement(project, 'building', id, original);
    return { ...structuredClone(original), kind: 'building', id, name: `${original.name} 副本`, ...point };
  }
  const original = structuredClone(source as Station | Candidate);
  const point = findPlacement(project, selection.kind, id, undefined, original.id, original.z, original);
  return selection.kind === 'station' ? { ...(original as Station), kind: 'station', id, name: `${original.name} 副本`, ...point } : { ...(original as Candidate), kind: 'candidate', id, name: `${original.name} 副本`, ...point };
}

export function deleteEntity(project: Project, selection: ObjectSelection): Project {
  return { ...project, scene: { ...project.scene, [selection.kind === 'building' ? 'buildings' : selection.kind === 'station' ? 'stations' : 'candidates']: project.scene[selection.kind === 'building' ? 'buildings' : selection.kind === 'station' ? 'stations' : 'candidates'].filter(item => item.id !== selection.id) } };
}

export function placementError(project: Project, selection: ObjectSelection, x: number, y: number, z: number): string | null {
  if (![x, y, z].every(Number.isFinite)) return '位置与高度必须是有限数字';
  if (selection.kind === 'building') {
    const building = project.scene.buildings.find(item => item.id === selection.id);
    if (!building) return '找不到该建筑';
    const bounds = footprint(building, x, y);
    if (bounds.left < 0 || bounds.bottom < 0 || bounds.right > project.scene.widthM || bounds.top > project.scene.heightM) return '建筑必须完整位于场景边界内';
    const moved = { ...building, x, y };
    if (project.scene.buildings.some(other => other.id !== building.id && overlapsBuildings(moved, other))) return '建筑不能与其他建筑重叠';
    return null;
  }
  if (x < 0 || y < 0 || x > project.scene.widthM || y > project.scene.heightM) return '位置超出场景边界';
  if (selection.kind === 'station' && (z <= 0 || z > 500)) return '基站高度必须大于 0 且不超过 500 m';
  if (selection.kind === 'candidate' && (z <= 0 || z > 500)) return '候选站点高度必须大于 0 且不超过 500 m';
  const blocking = project.scene.buildings.find(building => insideBuilding(building, x, y) && z < building.baseZ + building.heightM - 1e-8 && z > building.baseZ + 1e-8);
  if (blocking) return `${selection.kind === 'station' ? '基站' : '候选站点'}不能位于“${blocking.name}”楼内；屋顶位置允许`;
  return null;
}
