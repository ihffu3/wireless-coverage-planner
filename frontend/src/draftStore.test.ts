import { describe, expect, it } from 'vitest';
import { draftStorageKey, readDraft, writeDraft, type DraftStorage } from './draftStore';

function memoryStorage(initial: Record<string, string> = {}): DraftStorage {
  const values = new Map(Object.entries(initial));
  return { get length() { return values.size; }, key: index => [...values.keys()][index] ?? null, getItem: key => values.get(key) ?? null, setItem: (key, value) => { values.set(key, value); }, removeItem: key => { values.delete(key); } };
}
const radioConfig = { frequencyHz: 2.4e9, bandwidthHz: 20e6, noiseFigureDb: 7, receiverGainDbi: 0, gridStepM: .5, receiverHeightM: 1.5, rxThresholdDbm: -95, sinrThresholdDb: 5, model: 'log-distance', pathLossExponent: 2.7, referenceDistanceM: 1 };

describe('draft storage', () => {
  it('round trips a versioned draft and reports a corrupt payload without deleting it', () => {
    const storage = memoryStorage();
    const key = draftStorageKey('draft:abc', 1, 0);
    expect(writeDraft(storage, key, { projectKey: 'draft:abc', schemaVersion: 1, revision: 0, project: { id: '', name: 'local', schemaVersion: 1, revision: 0, createdAt: 't', updatedAt: 't', scene: { widthM: 1, heightM: 1, buildings: [], stations: [], candidates: [] }, radioConfig }, drafts: {} })).toMatchObject({ ok: true });
    expect(readDraft(storage, key).status).toBe('available');
    const broken = memoryStorage({ d1: '{bad json' });
    expect(readDraft(broken, 'd1').status).toBe('corrupt');
  });

  it('retains a recoverable export value when quota or storage access fails', () => {
    const full: DraftStorage = { length: 0, key: () => null, getItem: () => null, setItem: () => { throw new DOMException('full', 'QuotaExceededError'); }, removeItem: () => {} };
    expect(writeDraft(full, draftStorageKey('draft:abc', 1, 0), { projectKey: 'draft:abc', schemaVersion: 1, revision: 0, project: { name: 'local' }, drafts: {} })).toMatchObject({ ok: false, exportJson: expect.stringContaining('local') });
  });

  it('detects another active writer instead of replacing its draft', () => {
    const storage = memoryStorage();
    const key = draftStorageKey('draft:abc', 1, 0);
    const first = writeDraft(storage, key, { projectKey: 'draft:abc', schemaVersion: 1, revision: 0, writerId: 'one', project: { id: '', name: 'p', createdAt: 't', updatedAt: 't', schemaVersion: 1, revision: 0, scene: { widthM: 1, heightM: 1, buildings: [], stations: [], candidates: [] }, radioConfig }, drafts: {} });
    expect(first).toMatchObject({ ok: true });
    expect(writeDraft(storage, key, { projectKey: 'draft:abc', schemaVersion: 1, revision: 0, writerId: 'two', project: { id: '', name: 'p', createdAt: 't', updatedAt: 't', schemaVersion: 1, revision: 0, scene: { widthM: 1, heightM: 1, buildings: [], stations: [], candidates: [] }, radioConfig }, drafts: {} }, 'one')).toMatchObject({ ok: false, reason: 'writer-conflict' });
    expect(writeDraft(storage, key, { projectKey: 'draft:abc', schemaVersion: 1, revision: 0, writerId: 'two', writtenAt: Date.now() + 60_000, project: { id: '', name: 'p', createdAt: 't', updatedAt: 't', schemaVersion: 1, revision: 0, scene: { widthM: 1, heightM: 1, buildings: [], stations: [], candidates: [] }, radioConfig }, drafts: {} })).toMatchObject({ ok: false, reason: 'writer-conflict' });
    expect(writeDraft(storage, key, { projectKey: 'draft:abc', schemaVersion: 1, revision: 0, writerId: 'two', project: { id: '', name: 'p', createdAt: 't', updatedAt: 't', schemaVersion: 1, revision: 0, scene: { widthM: 1, heightM: 1, buildings: [], stations: [], candidates: [] }, radioConfig }, drafts: {} }, undefined, true)).toMatchObject({ ok: true });
  });

  it('finds old revision drafts separately and flags malformed draft entries as corrupt', async () => {
    const { findDraft, draftStorageKey } = await import('./draftStore');
    const storage = memoryStorage();
    writeDraft(storage, draftStorageKey('project:p1', 1, 2), { projectKey: 'project:p1', schemaVersion: 1, revision: 2, writerId: 'one', project: { id: 'p1', name: 'p', createdAt: 't', updatedAt: 't', schemaVersion: 1, revision: 2, scene: { widthM: 1, heightM: 1, buildings: [], stations: [], candidates: [] }, radioConfig }, drafts: {} });
    expect(findDraft(storage, 'project:p1', 1, 3)).toMatchObject({ status: 'found', exactRevision: false });
    const malformed = memoryStorage({ [draftStorageKey('draft:p', 1, 0)]: JSON.stringify({ version: 1, projectKey: 'draft:p', schemaVersion: 1, revision: 0, writtenAt: Date.now(), project: { id: '', schemaVersion: 1, revision: 0, scene: {}, radioConfig: {} }, drafts: [] }) });
    expect(findDraft(malformed, 'draft:p', 1, 0)).toMatchObject({ status: 'corrupt' });
  });
});
