import type { Experiment, Project } from './types';

export function snapshotAsNewProject(experiment: Experiment, now = new Date().toISOString()): Project {
  const snapshot = experiment.inputSnapshot;
  return {
    id: '', name: snapshot.name, schemaVersion: 1, revision: 0,
    createdAt: now, updatedAt: now,
    scene: structuredClone(snapshot.scene),
    radioConfig: structuredClone(snapshot.radioConfig),
  };
}
