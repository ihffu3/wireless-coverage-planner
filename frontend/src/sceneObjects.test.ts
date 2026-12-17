import { describe, expect, it, vi } from 'vitest';
import { syncSceneObjects, type SceneObjectRecord, type SceneObjectSpec } from './sceneObjects';

type Entity = { value: number; disposed: boolean };
const makeSpec = (key: string, geometryKey: string, transformKey: string, materialKey: string, value = 1): SceneObjectSpec<Entity> => ({
  key, geometryKey, transformKey, materialKey,
  create: () => ({ value, disposed: false }),
  updateGeometry: entity => { entity.value = value; },
  updateTransform: entity => { entity.value = value; },
  updateMaterial: entity => { entity.value = value; },
  dispose: entity => { entity.disposed = true; },
});

describe('syncSceneObjects', () => {
  it('keeps keyed objects and applies only the changed geometry, transform, and material updates', () => {
    const first = vi.fn(); const transform = vi.fn(); const material = vi.fn();
    const spec: SceneObjectSpec<Entity> = { ...makeSpec('station:1', 'cylinder:1', 'at:1', 'blue'), updateGeometry: first, updateTransform: transform, updateMaterial: material };
    const current = syncSceneObjects(new Map(), [spec]);
    const entity = current.get('station:1')!.entity;
    const updated = syncSceneObjects(current, [{ ...spec, geometryKey: 'cylinder:2', transformKey: 'at:2', materialKey: 'orange' }]);
    expect(updated.get('station:1')!.entity).toBe(entity);
    expect(first).toHaveBeenCalledTimes(1);
    expect(transform).toHaveBeenCalledTimes(1);
    expect(material).toHaveBeenCalledTimes(1);
    expect(updated.get('station:1')).toMatchObject({ geometryKey: 'cylinder:2', transformKey: 'at:2', materialKey: 'orange' });
  });

  it('disposes a deleted or hidden object exactly once and creates its replacement only when identity changes', () => {
    const original = syncSceneObjects(new Map(), [makeSpec('candidate:1', 'sphere', 'at:1', 'teal')]);
    const entity = original.get('candidate:1')!.entity;
    const empty = syncSceneObjects(original, []);
    expect(entity.disposed).toBe(true);
    expect(empty.size).toBe(0);
    expect(() => syncSceneObjects(empty, [])).not.toThrow();
    const replacement = syncSceneObjects(empty, [makeSpec('candidate:2', 'sphere', 'at:2', 'teal')]);
    expect(replacement.get('candidate:2')!.entity).not.toBe(entity);
  });

  it('does not recreate an entity when descriptors are unchanged', () => {
    const spec = makeSpec('building:b1', 'box:8x6x12', 'xyz:1,2,0', 'gray');
    const first = syncSceneObjects(new Map(), [spec]);
    const second = syncSceneObjects(first, [spec]);
    expect(second.get(spec.key)!.entity).toBe(first.get(spec.key)!.entity);
    expect(second.get(spec.key)!.entity.disposed).toBe(false);
  });

  it('does not rebuild geometry or materials for a transform-only edit', () => {
    const geometry = vi.fn(); const transform = vi.fn(); const material = vi.fn();
    const spec: SceneObjectSpec<Entity> = { ...makeSpec('building:b1', 'box:10x10x10', 'at:1', 'gray'), updateGeometry: geometry, updateTransform: transform, updateMaterial: material };
    const first = syncSceneObjects(new Map(), [spec]); const entity = first.get(spec.key)!.entity;
    const next = syncSceneObjects(first, [{ ...spec, transformKey: 'at:2' }]);
    expect(next.get(spec.key)!.entity).toBe(entity);
    expect(geometry).not.toHaveBeenCalled();
    expect(transform).toHaveBeenCalledTimes(1);
    expect(material).not.toHaveBeenCalled();
  });
});
