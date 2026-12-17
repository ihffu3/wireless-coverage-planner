import { describe, expect, it } from 'vitest';
import type { Project } from './types';
import { commitField, createHistory, draftKey, isEditorDirty, mergeSavedResponse, pushHistory, recordDomainEdit, restoreSnapshot, snapshot, stepHistory } from './projectEditor';

const base: Project = { id: 'p1', name: 'A', schemaVersion: 1, revision: 4, createdAt: 'created', updatedAt: 'updated', scene: { widthM: 20, heightM: 10, buildings: [], stations: [], candidates: [] }, radioConfig: { frequencyHz: 2.4e9, bandwidthHz: 20e6, noiseFigureDb: 7, receiverGainDbi: 0, gridStepM: 5, receiverHeightM: 1.5, rxThresholdDbm: -95, sinrThresholdDb: 5, model: 'log-distance', pathLossExponent: 2.7, referenceDistanceM: 1 } };

describe('project editor history', () => {
  it('derives dirty from saved content and pending raw drafts', () => {
    expect(isEditorDirty(base, structuredClone(base), {})).toBe(false);
    expect(isEditorDirty({ ...base, name: 'B' }, base, {})).toBe(true);
    expect(isEditorDirty(base, base, { x: { scope: 'station:s1', field: 'x', raw: '', valid: false } })).toBe(true);
  });

  it('restores saved fields while preserving current server identity metadata', () => {
    const current = { ...base, id: 'server-new', revision: 7, createdAt: 'new-created', updatedAt: 'new-updated' };
    const restored = restoreSnapshot(current, snapshot({ ...base, id: '', revision: 0, name: 'before' }, {}));
    expect(restored.project).toMatchObject({ id: 'server-new', revision: 7, createdAt: 'new-created', updatedAt: 'new-updated', name: 'before' });
  });

  it('bounds history, clears redo on branch edits, and moves snapshots both ways', () => {
    let history = createHistory(2, 1024 * 1024);
    history = pushHistory(history, snapshot(base, {}));
    history = pushHistory(history, snapshot({ ...base, name: 'B' }, {}));
    history = pushHistory(history, snapshot({ ...base, name: 'C' }, {}));
    expect(history.undo).toHaveLength(2);
    const undone = stepHistory(history, snapshot({ ...base, name: 'D' }, {}), 'undo');
    expect(undone.snapshot?.project.name).toBe('C');
    expect(stepHistory(undone.history, undone.snapshot!, 'redo').snapshot?.project.name).toBe('D');
    expect(pushHistory(undone.history, snapshot({ ...base, name: 'branch' }, {})).redo).toHaveLength(0);
  });

  it('preserves later domain edits when a save response arrives for an older sequence', () => {
    const submitted = { ...base, name: 'submitted' };
    const response = { ...submitted, revision: 5, updatedAt: 'saved' };
    const current = { ...base, name: 'typed while saving' };
    const merged = mergeSavedResponse(current, 3, 4, response);
    expect(merged.project).toMatchObject({ name: current.name, revision: 5, updatedAt: 'saved' });
    expect(merged.saved.name).toBe('submitted');
    expect(merged.unchanged).toBe(false);
  });

  it('scopes drafts by entity and field without colliding on repeated labels', () => {
    expect(draftKey('station:s1', 'x')).not.toBe(draftKey('station:s2', 'x'));
    expect(draftKey('station:s1', 'antenna.gainDbi')).not.toBe(draftKey('station:s1', 'x'));
  });

  it('does not create a history entry for a blur that submits the unchanged domain value', () => {
    const history = createHistory();
    expect(recordDomainEdit(history, snapshot(base, {}), structuredClone(base))).toBe(history);
    expect(recordDomainEdit(history, snapshot(base, {}), { ...base, radioConfig: { ...base.radioConfig, gridStepM: 6 } }).undo).toHaveLength(1);
  });

  it('undoes a committed numeric edit without restoring the just-committed raw text', () => {
    const scope = 'station:s1';
    const original = snapshot(base, { [draftKey(scope, 'txPowerDbm')]: { scope, field: 'txPowerDbm', raw: '6', valid: true } });
    const committed = commitField(createHistory(), original, scope, 'txPowerDbm', { ...base, name: 'committed' });
    const undone = stepHistory(committed.history, committed.snapshot, 'undo').snapshot!;
    expect(undone.project.name).toBe(base.name);
    expect(undone.drafts[draftKey(scope, 'txPowerDbm')]).toBeUndefined();
  });
});
