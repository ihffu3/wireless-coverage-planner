import * as THREE from 'three';

/** Releases owned geometries/materials once, including shared scene-level resources. */
export function disposeSceneResources(root: THREE.Object3D, shared: readonly THREE.Material[] = []): void {
  const geometries = new Set<THREE.BufferGeometry>();
  const materials = new Set<THREE.Material>(shared);
  root.traverse(object => {
    if ('geometry' in object && object.geometry instanceof THREE.BufferGeometry) geometries.add(object.geometry);
    if ('material' in object) {
      const value = object.material;
      if (Array.isArray(value)) value.forEach(material => materials.add(material));
      else if (value instanceof THREE.Material) materials.add(value);
    }
  });
  geometries.forEach(geometry => geometry.dispose());
  materials.forEach(material => material.dispose());
}

export function setObjectVisibility(object: THREE.Object3D, visible: boolean): void {
  object.visible = visible;
}

export function edgesFromBoxGeometry(source: THREE.BufferGeometry): THREE.EdgesGeometry {
  const edges = new THREE.EdgesGeometry(source);
  source.dispose();
  return edges;
}

export function scaleReferenceMeters(width: number, height: number): number {
  return Math.max(1, Math.round(Math.max(width, height) / 4));
}

export function isDragSessionCurrent(input: {
  dragSession: string;
  currentSession: string;
  draggedEntity: object;
  currentEntity: object | undefined;
  editMode: boolean;
  visible: boolean;
}): boolean {
  return input.dragSession === input.currentSession && input.draggedEntity === input.currentEntity && input.editMode && input.visible;
}

export function nearestSceneIntersection(hits: readonly THREE.Intersection[]): THREE.Intersection | undefined {
  let entity: THREE.Intersection | undefined;
  let point: THREE.Intersection | undefined;
  for (const hit of hits) {
    if (!(hit.object instanceof THREE.Points)) {
      if (!entity || hit.distance < entity.distance) entity = hit;
      continue;
    }
    const offset = hit.distanceToRay ?? hit.distance;
    const bestOffset = point ? (point.distanceToRay ?? point.distance) : Infinity;
    if (!point || offset < bestOffset || (offset === bestOffset && hit.distance < point.distance)) point = hit;
  }
  // A solid object in front of the aimed cell retains normal depth-based picking.
  return entity && (!point || entity.distance <= point.distance) ? entity : point;
}
