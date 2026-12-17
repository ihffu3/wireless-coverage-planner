export type SceneObjectSpec<T> = {
  key: string;
  geometryKey: string;
  transformKey: string;
  materialKey: string;
  create: () => T;
  updateGeometry: (entity: T) => void;
  updateTransform: (entity: T) => void;
  updateMaterial: (entity: T) => void;
  dispose: (entity: T) => void;
};

export type SceneObjectRecord<T> = Pick<SceneObjectSpec<T>, 'geometryKey' | 'transformKey' | 'materialKey' | 'dispose'> & { entity: T };

/** Reconciles visible scene objects while retaining unchanged identities and disposing removed ones. */
export function syncSceneObjects<T>(
  current: ReadonlyMap<string, SceneObjectRecord<T>>,
  desired: readonly SceneObjectSpec<T>[],
): Map<string, SceneObjectRecord<T>> {
  const next = new Map<string, SceneObjectRecord<T>>();
  const desiredKeys = new Set(desired.map(spec => spec.key));
  for (const [key, record] of current) if (!desiredKeys.has(key)) record.dispose(record.entity);

  for (const spec of desired) {
    const old = current.get(spec.key);
    if (!old) {
      next.set(spec.key, { entity: spec.create(), geometryKey: spec.geometryKey, transformKey: spec.transformKey, materialKey: spec.materialKey, dispose: spec.dispose });
      continue;
    }
    if (old.geometryKey !== spec.geometryKey) spec.updateGeometry(old.entity);
    if (old.transformKey !== spec.transformKey) spec.updateTransform(old.entity);
    if (old.materialKey !== spec.materialKey) spec.updateMaterial(old.entity);
    next.set(spec.key, { entity: old.entity, geometryKey: spec.geometryKey, transformKey: spec.transformKey, materialKey: spec.materialKey, dispose: spec.dispose });
  }
  return next;
}
