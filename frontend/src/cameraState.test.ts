import { describe, expect, it } from 'vitest';
import { cameraSceneKey, cameraTarget, canRestoreCamera } from './cameraState';

describe('scene camera lifecycle', () => {
  it('keeps camera state while editing the same scene but resets when scene identity or size changes', () => {
    const key = cameraSceneKey('campus', 400, 300);
    expect(canRestoreCamera(key, cameraSceneKey('campus', 400, 300))).toBe(true);
    expect(canRestoreCamera(key, cameraSceneKey('office', 400, 300))).toBe(false);
    expect(canRestoreCamera(key, cameraSceneKey('campus', 180, 120))).toBe(false);
  });

  it('targets the center of business east/north scene bounds in Three coordinates', () => {
    expect(cameraTarget(180, 120)).toEqual({ x: 90, y: 0, z: -60 });
  });
});
