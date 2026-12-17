import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { nearestSceneIntersection } from './sceneRuntime';

describe('current heatmap picking', () => {
  it('selects the aimed grid index even when a neighbouring point lies nearer along the ray', () => {
    const camera = new THREE.PerspectiveCamera(42, 858 / 393, 0.1, 15000);
    camera.position.set(200, 580, -149.999);
    camera.lookAt(200, 0, -150); camera.updateMatrixWorld();
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute([5, 1.56, -5, 15, 1.56, -5, 5, 1.56, -15], 3));
    const material = new THREE.PointsMaterial();
    const cloud = new THREE.Points(geometry, material); cloud.updateMatrixWorld();
    const aimed = new THREE.Vector3(5, 1.5, -5).project(camera);
    const raycaster = new THREE.Raycaster(); raycaster.params.Points.threshold = 10;
    raycaster.setFromCamera(new THREE.Vector2(aimed.x, aimed.y), camera);
    const hits = raycaster.intersectObject(cloud);
    expect(hits[0].index).toBe(1); // Standard depth order prefers the adjacent cell.
    expect(nearestSceneIntersection(hits)?.index).toBe(0);
    geometry.dispose(); material.dispose();
  });

  it('keeps a visible entity in front of the aimed heatmap point selectable', () => {
    const cloud = new THREE.Points(); const entity = new THREE.Group();
    const neighbour = { object: cloud, distance: 50, distanceToRay: 9, point: new THREE.Vector3(), index: 1 };
    const aimed = { object: cloud, distance: 70, distanceToRay: 0.01, point: new THREE.Vector3(), index: 0 };
    const blocker = { object: entity, distance: 60, point: new THREE.Vector3() };
    expect(nearestSceneIntersection([neighbour, blocker, aimed])).toBe(blocker);
    expect(nearestSceneIntersection([neighbour, aimed, { ...blocker, distance: 80 }])).toBe(aimed);
    expect(nearestSceneIntersection([])).toBeUndefined();
    cloud.geometry.dispose(); (cloud.material as THREE.Material).dispose();
  });
});
