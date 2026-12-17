import { validateProject } from './validation';

export type DraftEnvelope = { version: 1; projectKey: string; schemaVersion: number; revision: number; writerId?: string; writtenAt: number; project: unknown; drafts: unknown };
export type DraftStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem' | 'key' | 'length'>;
export type DraftRead = { status: 'missing' } | { status: 'available'; value: DraftEnvelope } | { status: 'corrupt'; error: string };
export type DraftWrite = { ok: true } | { ok: false; reason: 'writer-conflict' | 'storage-error' | 'too-large' | 'corrupt-existing'; exportJson: string; error?: string };
export const DRAFT_LIMIT_BYTES = 2 * 1024 * 1024;

export function draftStorageKey(identity: string, schemaVersion: number, revision: number): string {
  return `wireless-editor-draft:v1:${encodeURIComponent(identity)}:${schemaVersion}:${revision}`;
}

export function findDraft(storage: DraftStorage, identity: string, schemaVersion: number, revision: number): { status: 'missing' } | { status: 'found'; value: DraftEnvelope; exactRevision: boolean } | { status: 'corrupt'; error: string } {
  const prefix = `wireless-editor-draft:v1:${encodeURIComponent(identity)}:${schemaVersion}:`;
  const exact = readDraft(storage, draftStorageKey(identity, schemaVersion, revision));
  if (exact.status === 'available') return { status: 'found', value: exact.value, exactRevision: true };
  if (exact.status === 'corrupt') return exact;
  try {
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index);
      if (!key?.startsWith(prefix) || key === draftStorageKey(identity, schemaVersion, revision)) continue;
      const candidate = readDraft(storage, key);
      if (candidate.status === 'corrupt') return candidate;
      if (candidate.status === 'available') return { status: 'found', value: candidate.value, exactRevision: false };
    }
  } catch (error) { return { status: 'corrupt', error: message(error) }; }
  return { status: 'missing' };
}

export function listDrafts(storage: DraftStorage): { items: DraftEnvelope[]; corrupt: string[] } {
  const items: DraftEnvelope[] = [], corrupt: string[] = [];
  try {
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index); if (!key?.startsWith('wireless-editor-draft:v1:')) continue;
      const result = readDraft(storage, key);
      if (result.status === 'available') items.push(result.value);
      else if (result.status === 'corrupt') corrupt.push(result.error);
    }
  } catch (error) { corrupt.push(message(error)); }
  items.sort((a, b) => b.writtenAt - a.writtenAt);
  return { items, corrupt };
}

export function readDraft(storage: DraftStorage, key: string): DraftRead {
  let raw: string | null;
  try { raw = storage.getItem(key); } catch (error) { return { status: 'corrupt', error: message(error) }; }
  if (raw == null) return { status: 'missing' };
  try {
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('草稿不是对象');
    const item = value as Partial<DraftEnvelope>;
    if (item.version !== 1 || typeof item.projectKey !== 'string' || !Number.isInteger(item.schemaVersion) || !Number.isInteger(item.revision) || !Number.isFinite(item.writtenAt) || (item.writerId !== undefined && typeof item.writerId !== 'string') || !isRecord(item.project) || !isRecord(item.drafts)) throw new Error('草稿字段不符合版本格式');
    const schemaVersion = item.schemaVersion as number, revision = item.revision as number;
    for (const [key, draft] of Object.entries(item.drafts)) if (!isRecord(draft) || typeof draft.scope !== 'string' || typeof draft.field !== 'string' || typeof draft.raw !== 'string' || typeof draft.valid !== 'boolean' || key !== `${draft.scope}\u001f${draft.field}`) throw new Error('草稿字段内容不符合格式');
    const project = item.project;
    if (!isProjectShape(project) || project.schemaVersion !== schemaVersion || project.revision !== revision) throw new Error('草稿工程结构不符合格式');
    if (project.id && item.projectKey !== `project:${project.id}`) throw new Error('草稿工程身份与记录键不一致');
    if (!project.id && (!item.projectKey.startsWith('draft:') || item.projectKey.length <= 'draft:'.length)) throw new Error('未保存草稿缺少稳定身份');
    if (key !== draftStorageKey(item.projectKey, schemaVersion, revision)) throw new Error('草稿键与工程修订不一致');
    if (validateProject(project as never).length) throw new Error('草稿工程内容未通过项目校验');
    return { status: 'available', value: item as DraftEnvelope };
  } catch (error) { return { status: 'corrupt', error: message(error) }; }
}

export function writeDraft(storage: DraftStorage, key: string, value: Omit<DraftEnvelope, 'version' | 'writtenAt'> & { writtenAt?: number }, ownerId?: string, takeover = false): DraftWrite {
  const payload: DraftEnvelope = { ...value, version: 1, writtenAt: value.writtenAt ?? Date.now() };
  let exportJson: string;
  try { exportJson = JSON.stringify(payload, null, 2); }
  catch (error) { return { ok: false, reason: 'storage-error', exportJson: '', error: message(error) }; }
  if (new TextEncoder().encode(exportJson).byteLength > DRAFT_LIMIT_BYTES) return { ok: false, reason: 'too-large', exportJson };
  try {
    const prior = readDraft(storage, key);
    if (prior.status === 'corrupt') return { ok: false, reason: 'corrupt-existing', exportJson, error: prior.error };
    if (prior.status === 'available' && prior.value.writerId !== payload.writerId && !takeover) {
      return { ok: false, reason: 'writer-conflict', exportJson };
    }
    if (ownerId && prior.status === 'available' && prior.value.writerId && prior.value.writerId !== ownerId && prior.value.writerId !== payload.writerId) return { ok: false, reason: 'writer-conflict', exportJson };
    storage.setItem(key, exportJson);
    return { ok: true };
  } catch (error) { return { ok: false, reason: 'storage-error', exportJson, error: message(error) }; }
}

function isRecord(value: unknown): value is Record<string, unknown> { return typeof value === 'object' && value !== null && !Array.isArray(value); }
function finiteFields(value: Record<string, unknown>, names: string[]) { return names.every(name => typeof value[name] === 'number' && Number.isFinite(value[name])); }
function textFields(value: Record<string, unknown>, names: string[]) { return names.every(name => typeof value[name] === 'string'); }
function isProjectShape(value: Record<string, unknown>): boolean {
  if (!textFields(value, ['id', 'name', 'createdAt', 'updatedAt']) || value.schemaVersion !== 1 || !Number.isInteger(value.revision)) return false;
  const scene = value.scene, radio = value.radioConfig;
  if (!isRecord(scene) || !isRecord(radio) || !Array.isArray(scene.buildings) || !Array.isArray(scene.stations) || !Array.isArray(scene.candidates)) return false;
  if (!finiteFields(scene, ['widthM', 'heightM'])) return false;
  if (!finiteFields(radio, ['frequencyHz', 'bandwidthHz', 'noiseFigureDb', 'receiverGainDbi', 'gridStepM', 'receiverHeightM', 'rxThresholdDbm', 'sinrThresholdDb', 'pathLossExponent', 'referenceDistanceM']) || !['free-space', 'log-distance'].includes(String(radio.model))) return false;
  const buildingFields = ['x', 'y', 'baseZ', 'widthM', 'depthM', 'heightM', 'yawDeg', 'obstructionLossDb'];
  if (!scene.buildings.every(item => isRecord(item) && textFields(item, ['id', 'name']) && finiteFields(item, buildingFields))) return false;
  if (!scene.stations.every(item => isRecord(item) && textFields(item, ['id', 'name']) && finiteFields(item, ['x', 'y', 'z', 'txPowerDbm', 'feederLossDb']) && typeof item.enabled === 'boolean' && isRecord(item.antenna) && ['omni', 'sector'].includes(String(item.antenna.kind)) && finiteFields(item.antenna, ['gainDbi', 'azimuthDeg', 'downtiltDeg', 'hpbwHDeg', 'hpbwVDeg', 'maxAttenuationDb']))) return false;
  if (!scene.candidates.every(item => isRecord(item) && textFields(item, ['id', 'name']) && finiteFields(item, ['x', 'y', 'z', 'cost']) && Array.isArray(item.allowedPowerDbm) && item.allowedPowerDbm.every(power => typeof power === 'number' && Number.isFinite(power)))) return false;
  return true;
}
function message(error: unknown): string { return error instanceof Error ? error.message : '浏览器草稿存储不可用'; }
