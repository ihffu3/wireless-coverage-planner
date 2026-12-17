export type CameraSceneKey = string;
export function cameraSceneKey(projectId: string, widthM: number, heightM: number): CameraSceneKey { return JSON.stringify([projectId, widthM, heightM]); }
export function canRestoreCamera(snapshotKey: CameraSceneKey, sceneKey: CameraSceneKey): boolean { return snapshotKey === sceneKey; }
export function cameraTarget(widthM: number, heightM: number) { return { x: widthM / 2, y: 0, z: -heightM / 2 }; }
