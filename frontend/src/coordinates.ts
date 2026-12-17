import type { Vector3 } from 'three';

export type BusinessPoint = { x: number; y: number; z: number };
export type ThreePoint = { x: number; y: number; z: number };

// The single boundary between business east/north/up and Three east/up/south.
export function toThree(point: BusinessPoint): ThreePoint { return { x: point.x, y: point.z, z: -point.y }; }
export function fromThree(point: Vector3 | ThreePoint): BusinessPoint { return { x: point.x, y: -point.z, z: point.y }; }
// Business yaw is CCW from east; under the reflected north-to-negative-Z basis
// this is the same positive right-hand rotation around Three's up axis.
export function yawToThree(yawDeg: number): number { return yawDeg; }
