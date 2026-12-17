import { describe, expect, it, vi } from 'vitest';
import * as THREE from 'three';
import { disposeSceneResources, edgesFromBoxGeometry, isDragSessionCurrent, scaleReferenceMeters, setObjectVisibility } from './sceneRuntime';

describe('scene runtime resource ownership', () => {
  it('disposes owned geometry, per-object and shared materials once', () => {
    const root = new THREE.Group();
    const geometry = new THREE.BoxGeometry();
    const shared = new THREE.MeshStandardMaterial();
    const own = new THREE.MeshStandardMaterial();
    const geometryDispose = vi.spyOn(geometry, 'dispose');
    const sharedDispose = vi.spyOn(shared, 'dispose');
    const ownDispose = vi.spyOn(own, 'dispose');
    root.add(new THREE.Mesh(geometry, shared), new THREE.Mesh(geometry, own));

    disposeSceneResources(root, [shared]);

    expect(geometryDispose).toHaveBeenCalledTimes(1);
    expect(sharedDispose).toHaveBeenCalledTimes(1);
    expect(ownDispose).toHaveBeenCalledTimes(1);
  });

  it('can hide entities so they cannot participate in rendered picking', () => {
    const entity = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial());
    setObjectVisibility(entity, false);
    expect(entity.visible).toBe(false);
  });

  it('releases the temporary box geometry after deriving scene bounds edges', () => {
    const box = new THREE.BoxGeometry(20, 1, 30); const dispose = vi.spyOn(box, 'dispose');
    const edges = edgesFromBoxGeometry(box);
    expect(edges).toBeInstanceOf(THREE.EdgesGeometry);
    expect(dispose).toHaveBeenCalledTimes(1);
    edges.dispose();
  });

  it('recomputes scale bar reference length when scene dimensions change', () => {
    expect(scaleReferenceMeters(100, 80)).toBe(25);
    expect(scaleReferenceMeters(400, 180)).toBe(100);
  });

  it('rejects drag commits after session, entity, visibility, or edit mode changes', () => {
    const entity = {};
    const active = { dragSession: 'editor-1', currentSession: 'editor-1', draggedEntity: entity, currentEntity: entity, editMode: true, visible: true };
    expect(isDragSessionCurrent(active)).toBe(true);
    expect(isDragSessionCurrent({ ...active, currentSession: 'editor-2' })).toBe(false);
    expect(isDragSessionCurrent({ ...active, currentEntity: {} })).toBe(false);
    expect(isDragSessionCurrent({ ...active, visible: false })).toBe(false);
    expect(isDragSessionCurrent({ ...active, editMode: false })).toBe(false);
  });
});
