import type { ComponentProps } from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from './api';
import { lazyView } from './LazyView';
import { useCalculationTask } from './useCalculationTask';
import { useExperimentBrowser } from './useExperimentBrowser';
import { validateProject } from './validation';
import { heatmapLegendStops } from './heatmap';
import { DraftValidity } from './FieldControls';
import { EditorPanel } from './EditorPanel';
import { ProjectActions } from './ProjectActions';
import { diagnosticLabel, diagnosticSpecs } from './diagnosticPresentation';
import { HelpDialog } from './HelpDialog';
import { applyStationsToProject, isCurrentSimulationBaseline, restoreStationsToProject, sameSimulationInputs } from './optimizationWorkflow';
import { snapshotAsNewProject } from './historySnapshot';
import { copyEntity, createEntity, deleteEntity, placementError, type ObjectKind, type ObjectSelection } from './sceneEditor';
import { EditorDialogs } from './EditorDialogs';
import { activeDraftClientKey, useProjectEditor } from './useProjectEditor';
import { listDrafts, type DraftEnvelope } from './draftStore';
import type { Building, CalibrationRecord, Candidate, CoverageClass, Example, Experiment, GridPoint, HelpDocument, HelpPage, Job, OptimizationRequest, OptimizationResult, Project, SimulationResult, Station } from './types';
import './styles.css';

const SceneView = lazyView<ComponentProps<typeof import('./SceneView').SceneView>>(() => import('./SceneView').then(module => ({ default: module.SceneView })), '三维场景');
const AnalysisPanel = lazyView<ComponentProps<typeof import('./AnalysisPanel').AnalysisPanel>>(() => import('./AnalysisPanel').then(module => ({ default: module.AnalysisPanel })), '诊断与校准');
const OptimizationPanel = lazyView<ComponentProps<typeof import('./OptimizationPanel').OptimizationPanel>>(() => import('./OptimizationPanel').then(module => ({ default: module.OptimizationPanel })), '部署优化');
const ExperimentPanel = lazyView<ComponentProps<typeof import('./ExperimentPanel').ExperimentPanel>>(() => import('./ExperimentPanel').then(module => ({ default: module.ExperimentPanel })), '实验记录');

type Metric = 'rxDbm' | 'sinrDb' | 'rateUpperBoundBps' | 'coverageClass';
const metricLabels: Record<Metric, string> = { rxDbm: '接收功率', sinrDb: 'SINR', rateUpperBoundBps: '理论速率上界', coverageClass: '盲区诊断' };
const metricRanges: Record<Exclude<Metric, 'coverageClass'>, { min: number; max: number; unit: string }> = { rxDbm: { min: -110, max: -40, unit: 'dBm' }, sinrDb: { min: -10, max: 30, unit: 'dB' }, rateUpperBoundBps: { min: 0, max: 200e6, unit: 'Mbps' } };
const newId = () => crypto.randomUUID();
const emptyProject = (): Project => ({ id: '', name: '未命名项目', schemaVersion: 1, revision: 0, createdAt: new Date().toISOString(), updatedAt: new Date().toISOString(), scene: { widthM: 400, heightM: 300, buildings: [], stations: [], candidates: [] }, radioConfig: { frequencyHz: 2.4e9, bandwidthHz: 20e6, noiseFigureDb: 7, receiverGainDbi: 0, gridStepM: 5, receiverHeightM: 1.5, rxThresholdDbm: -95, sinrThresholdDb: 5, model: 'log-distance', pathLossExponent: 2.7, referenceDistanceM: 1 } });
const projectBody = (project: Project, name = project.name): Omit<Project, 'id' | 'revision' | 'createdAt' | 'updatedAt'> => ({ schemaVersion: 1, name, scene: structuredClone(project.scene), radioConfig: structuredClone(project.radioConfig) });
const compact = (n: number | null, digits = 1) => n == null || !Number.isFinite(n) ? '—' : n.toLocaleString('zh-CN', { maximumFractionDigits: digits });

export default function App() {
  const editor = useProjectEditor();
  const { project, dirty, persisted, drafts } = editor;
  const invalidDrafts = useMemo(() => new Set(Object.entries(drafts).filter(([, draft]) => !draft.valid).map(([key]) => key)), [drafts]);
  const [transitionOpen, setTransitionOpen] = useState(false);
  const [transitionBusy, setTransitionBusy] = useState(false);
  const [transitionError, setTransitionError] = useState('');
  const transitionLoader = useRef<null | { load: () => Promise<Project>; wasSaved: boolean; after?: () => void }>(null);
  const transitionGeneration = useRef(0);
  const transitionLock = useRef(false);
  const transitionRequestLock = useRef(false);
  const transitionNeedsDecision = useRef(false);
  const discardOnTransition = useRef(false);
  const saveLock = useRef(false);
  const [examples, setExamples] = useState<Example[]>([]);
  const [saved, setSaved] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [revisionConflict, setRevisionConflict] = useState(false);
  const [selected, setSelected] = useState<ObjectSelection | null>(null);
  const [metric, setMetric] = useState<Metric>('rxDbm');
  const [result, setResult] = useState<SimulationResult | null>(null);
  const [baselineExperiment, setBaselineExperiment] = useState<Experiment | null>(null);
  const [baselineResult, setBaselineResult] = useState<SimulationResult | null>(null);
  const [resultSource, setResultSource] = useState<Project | null>(null);
  const [workspace, setWorkspace] = useState<'scene' | 'analysis' | 'optimization' | 'experiments'>('scene');
  const experiments = useExperimentBrowser(project?.id ?? '', editor.getSessionKey(), workspace === 'experiments');
  const experimentRecords = experiments.records;
  const selectedExperiment = experiments.selected;
  const selectedExperimentResult = experiments.selectedResult;
  const experimentListLoading = experiments.listLoading;
  const experimentDetailLoading = experiments.detailLoading;
  const experimentError = experiments.error;
  const [historySnapshotSource, setHistorySnapshotSource] = useState('');
  const [helpOpen, setHelpOpen] = useState(false);
  const [helpPage, setHelpPage] = useState<HelpPage>('user-guide');
  const [helpDocument, setHelpDocument] = useState<HelpDocument | null>(null);
  const [helpLoading, setHelpLoading] = useState(false);
  const [helpError, setHelpError] = useState('');
  const helpGeneration = useRef(0);
  const helpTrigger = useRef<HTMLButtonElement>(null);
  const previousFocus = useRef<HTMLElement | null>(null);
  const calculation = useCalculationTask(editor.getSessionKey());
  const optimizationTask = useCalculationTask(editor.getSessionKey());
  const { job, submitting } = calculation;
  const runGeneration = useRef(0);
  const [optimization, setOptimization] = useState<Experiment | null>(null);
  const [optimizationResult, setOptimizationResult] = useState<OptimizationResult | null>(null);
  const optimizationJob = optimizationTask.job;
  const optimizationSubmitting = optimizationTask.submitting;
  const [optimizationError, setOptimizationError] = useState('');
  const optimizationGeneration = useRef(0);
  const optimizationLock = useRef(false);
  const [previewOptimization, setPreviewOptimization] = useState(false);
  const [restoreRecord, setRestoreRecord] = useState<{ projectId: string; stations: Station[] } | null>(null);
  const [topView, setTopView] = useState(false);
  const [editMode, setEditMode] = useState(false);
  const [cameraRevision, setCameraRevision] = useState(0);
  const [layers, setLayers] = useState({ building: true, station: true, candidate: true, heatmap: true });
  const [probe, setProbe] = useState<GridPoint | null>(null);
  const [opening, setOpening] = useState(false);
  const patchEntityRef = useRef<(kind: ObjectKind, id: string, x: number, y: number) => boolean>(() => false);
  const moveSceneObject = useCallback((kind: ObjectKind, id: string, x: number, y: number) => patchEntityRef.current(kind, id, x, y), []);
  const recordProbe = useCallback((point: GridPoint) => setProbe(point), []);
  const selectSceneObject = useCallback((kind: ObjectKind, id: string) => setSelected({ kind, id }), []);
  const draftRegistry = useMemo(() => ({ revision: editor.sequence, get: editor.getDraft, set: editor.setRawDraft, clear: editor.clearRawDraft }), [editor.sequence, editor.getDraft, editor.setRawDraft, editor.clearRawDraft]);
  const errors = useMemo(() => project ? validateProject(project) : [], [project]);
  const stale = Boolean(result && project && resultSource && !sameSimulationInputs(project, resultSource));
  const refreshExperiments = () => { if (workspace === 'experiments') void experiments.refresh(); };
  const selectProject = (value: Project, wasSaved: boolean, clientKey?: string) => { const sameProject = project?.id === value.id; transitionGeneration.current += 1; transitionLock.current = false; transitionRequestLock.current = false; transitionNeedsDecision.current = false; discardOnTransition.current = false; transitionLoader.current = null; setTransitionOpen(false); setTransitionBusy(false); setTransitionError(''); runGeneration.current += 1; optimizationGeneration.current += 1; optimizationLock.current = false; experiments.reset(); calculation.reset(); optimizationTask.reset(); setBaselineExperiment(null); setBaselineResult(null); setOptimization(null); setOptimizationResult(null);  setOptimizationError(''); setPreviewOptimization(false); setRestoreRecord(null); setWorkspace('scene'); editor.install(value, wasSaved, clientKey ? { clientKey } : undefined); setSelected(null); setResult(null); setResultSource(null); setProbe(null);  setHistorySnapshotSource(''); setError(''); if (sameProject) void refreshExperiments(); };

  useEffect(() => {
    let active = true;
    const boot = async () => {
      const [list, projects] = await Promise.all([api.examples(), api.projects()]);
      if (!active) return;
      setExamples(list); setSaved(projects);
      let local: { items: DraftEnvelope[]; corrupt: string[] } = { items: [], corrupt: [] };
      try { local = listDrafts(window.localStorage); } catch (reason) { local.corrupt = [reason instanceof Error ? reason.message : '浏览器本地存储不可用']; }
      const candidate = local.items[0];
      if (candidate?.project && typeof candidate.project === 'object' && 'id' in candidate.project && typeof candidate.project.id === 'string' && candidate.project.id) {
        try {
          const current = await api.project(candidate.project.id);
          if (!active) return;
          selectProject(current, true); editor.offerRecovery(candidate, current);
        } catch {
          const initial = list.length ? await api.example('campus') : emptyProject();
          if (!active) return;
          selectProject(initial, false, activeDraftClientKey()); editor.offerRecovery(candidate);
        }
      } else {
        const initial = list.length ? await api.example('campus') : emptyProject();
        if (!active) return;
        selectProject(initial, false, activeDraftClientKey());
        if (candidate) editor.offerRecovery(candidate);
        else if (local.corrupt.length) editor.offerCorruptRecovery(`本地草稿读取失败：${local.corrupt[0]}。可以导出当前工程与编辑状态。`);
      }
    };
    void boot().catch(reason => active && setError(`无法连接本地服务：${reason instanceof Error ? reason.message : '未知错误'}`)).finally(() => active && setLoading(false));
    return () => { active = false; };
  }, []);
  const selectExperiment = (id: string) => experiments.select(id);
  const exportExperiment = async (id: string, format: 'json' | 'csv' | 'png' | 'html') => {
    const sessionKey = editor.getSessionKey();
    try {
      const { blob, filename } = await api.exportExperiment(id, format);
      if (sessionKey !== editor.getSessionKey()) return;
      const url = URL.createObjectURL(blob); const link = document.createElement('a');
      link.href = url; link.download = filename; document.body.append(link); link.click(); link.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (reason) { if (sessionKey === editor.getSessionKey()) setError(reason instanceof Error ? reason.message : `${format.toUpperCase()} 实验导出失败`); }
  };
  const refreshExperimentPanel = () => { void experiments.refresh(); };
  const loadExperimentSnapshot = (experiment: Experiment) => {
    void requestTransition(async () => snapshotAsNewProject(experiment), { after: () => setHistorySnapshotSource(experiment.id) });
  };

  const loadHelpPage = useCallback(async (page: HelpPage) => {
    const generation = ++helpGeneration.current;
    setHelpPage(page); setHelpDocument(null); setHelpLoading(true); setHelpError('');
    try { const content = await api.help(page); if (generation === helpGeneration.current) setHelpDocument(content); }
    catch (reason) { if (generation === helpGeneration.current) setHelpError(reason instanceof Error ? reason.message : '本机帮助资料读取失败'); }
    finally { if (generation === helpGeneration.current) setHelpLoading(false); }
  }, []);
  const openHelp = useCallback(() => {
    previousFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : helpTrigger.current;
    setHelpOpen(true); void loadHelpPage('user-guide');
  }, [loadHelpPage]);
  const closeHelp = useCallback(() => {
    helpGeneration.current += 1; setHelpOpen(false);
    window.setTimeout(() => previousFocus.current?.focus(), 0);
  }, []);

  const patchProject = useCallback((updater: (current: Project) => Project) => { setProbe(null); editor.edit(updater); }, [editor.edit]);
  const updateRadio = (key: keyof Project['radioConfig'], value: number | string) => patchProject(p => ({ ...p, radioConfig: { ...p.radioConfig, [key]: value } as Project['radioConfig'] }));

  const onCreateEntity = (kind: ObjectKind) => {
    if (!project) return;
    try {
      const typed = createEntity(project, kind, newId); const { kind: entityKind, ...entity } = typed;
      const next = { ...project, scene: { ...project.scene, buildings: entityKind === 'building' ? [...project.scene.buildings, entity as Building] : project.scene.buildings, stations: entityKind === 'station' ? [...project.scene.stations, entity as Station] : project.scene.stations, candidates: entityKind === 'candidate' ? [...project.scene.candidates, entity as Candidate] : project.scene.candidates } };
      editor.edit(() => next); setSelected({ kind: entityKind, id: entity.id }); setProbe(null); setError('');
    } catch (reason) { setError(reason instanceof Error ? reason.message : '无法新增对象'); }
  };
  const onCopyEntity = () => {
    if (!project || !selected) return;
    try {
      const typed = copyEntity(project, selected, newId); if (!typed) return;
      const { kind, ...entity } = typed;
      const next = { ...project, scene: { ...project.scene, buildings: kind === 'building' ? [...project.scene.buildings, entity as Building] : project.scene.buildings, stations: kind === 'station' ? [...project.scene.stations, entity as Station] : project.scene.stations, candidates: kind === 'candidate' ? [...project.scene.candidates, entity as Candidate] : project.scene.candidates } };
      editor.edit(() => next); setSelected({ kind, id: entity.id }); setProbe(null); setError('');
    } catch (reason) { setError(reason instanceof Error ? reason.message : '无法复制对象'); }
  };
  const onDeleteEntity = () => { if (!project || !selected) return; editor.edit(current => deleteEntity(current, selected)); setSelected(null); setProbe(null); setError(''); };
  const onPatchEntity = (selection: ObjectSelection, changes: Partial<Building> | Partial<Station> | Partial<Candidate>) => {
    if (!project) return false;
    const list = selection.kind === 'building' ? project.scene.buildings : selection.kind === 'station' ? project.scene.stations : project.scene.candidates;
    const source = list.find(item => item.id === selection.id);
    if (!source) return false;
    const updated = { ...source, ...changes };
    const preview = { ...project, scene: { ...project.scene, [selection.kind === 'building' ? 'buildings' : selection.kind === 'station' ? 'stations' : 'candidates']: list.map(item => item.id === selection.id ? updated : item) } } as Project;
    const placement = placementError(preview, selection, Number(updated.x), Number(updated.y), 'z' in updated ? Number(updated.z) : 0);
    if (placement) { setError(placement); return false; }
    editor.edit(() => preview); setProbe(null); setError(''); return true;
  };
  patchEntityRef.current = (kind, id, x, y) => onPatchEntity({ kind, id }, { x, y });

  const refreshSaved = async () => setSaved(await api.projects());
  const save = async (): Promise<boolean> => {
    if (saveLock.current) return false;
    if (!project || errors.length || editor.hasPendingDraft) { setError(errors[0] ?? (editor.hasPendingDraft ? '请先提交或修正仍在编辑的字段草稿。' : '项目尚未加载')); return false; }
    saveLock.current = true;
    const submittedSequence = editor.sequence;
    const submittedSession = editor.getSessionKey();
    try {
      const savedProject = persisted ? await api.save(project) : await api.save((({ id: _id, revision: _revision, createdAt: _created, updatedAt: _updated, ...rest }) => rest)(project) as Project);
      const outcome = editor.markSaved(savedProject, submittedSequence, submittedSession); void refreshSaved().catch(() => {});
      if (outcome === 'different-project') return false;
      if (outcome === 'new-edits') { setError('保存期间工程或字段草稿有新修改；已保存较早版本，请检查当前修改后再次保存。'); return false; }
      setError(''); setRevisionConflict(false); return true;
    } catch (reason) { const message = reason instanceof Error ? reason.message : '项目保存失败'; setError(message); setRevisionConflict(/\b409\b|revision|修订冲突/i.test(message)); return false; }
    finally { saveLock.current = false; }
  };
  const performTransition = async (alreadyLocked = false) => {
    if (transitionLock.current && !alreadyLocked) return false;
    const pending = transitionLoader.current; if (!pending) return false;
    transitionLock.current = true;
    const generation = ++transitionGeneration.current; setTransitionBusy(true); setTransitionError('');
    try {
      const value = await pending.load();
      if (generation !== transitionGeneration.current) return false;
      if (transitionNeedsDecision.current && discardOnTransition.current) editor.discardDraft();
      selectProject(value, pending.wasSaved); pending.after?.(); return true;
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : '载入工程失败';
      setTransitionError(message); setError(message); return false;
    } finally { transitionLock.current = false; if (generation === transitionGeneration.current) { setTransitionBusy(false); if (!transitionNeedsDecision.current) { transitionRequestLock.current = false; transitionLoader.current = null; } } }
  };
  const requestTransition = async (load: () => Promise<Project>, options: { wasSaved?: boolean; after?: () => void } = {}) => {
    if (transitionRequestLock.current || transitionLock.current || transitionOpen) return;
    transitionRequestLock.current = true;
    transitionLoader.current = { load, wasSaved: options.wasSaved ?? false, after: options.after };
    if (editor.dirty || editor.hasPendingDraft) { transitionNeedsDecision.current = true; setTransitionError(''); setTransitionOpen(true); return; }
    transitionNeedsDecision.current = false;
    await performTransition();
  };
  const saveAndContinue = async () => {
    if (transitionLock.current || saveLock.current) return;
    transitionLock.current = true; setTransitionBusy(true); setTransitionError('');
    discardOnTransition.current = false;
    const success = await save();
    if (!success) { transitionLock.current = false; setTransitionBusy(false); setTransitionError('保存未完成或期间出现新修改。当前工程仍保持打开。'); return; }
    await performTransition(true);
  };
  const discardAndContinue = () => { discardOnTransition.current = true; void performTransition(); };
  const cancelTransition = () => { if (transitionLock.current) return; transitionGeneration.current += 1; transitionRequestLock.current = false; transitionNeedsDecision.current = false; discardOnTransition.current = false; transitionLoader.current = null; setTransitionOpen(false); setTransitionError(''); };
  const openSaved = async (id: string) => { await requestTransition(() => api.project(id), { wasSaved: true, after: () => setOpening(false) }); };
  const saveConflictAsCopy = async () => {
    if (!project || errors.length || editor.hasPendingDraft || saveLock.current) return;
    saveLock.current = true;
    const submittedSequence = editor.sequence;
    const submittedSession = editor.getSessionKey();
    try { const copy = await api.create(projectBody(project)); const outcome = editor.markSaved(copy, submittedSequence, submittedSession); void refreshSaved().catch(() => {}); if (outcome !== 'different-project') { setRevisionConflict(false); setError(outcome === 'new-edits' ? '副本已保存；期间工程又有修改，请再次保存。' : '已另存为新工程。'); } }
    catch (reason) { setError(reason instanceof Error ? reason.message : '另存为新工程失败'); }
    finally { saveLock.current = false; }
  };

  const run = async () => {
    if (!project || errors.length || invalidDrafts.size || calculation.isActive() || submitting || job && ['queued', 'running'].includes(job.status)) { if (invalidDrafts.size) setError(`请修正：${[...invalidDrafts].join('、')}`); return; }
    setError(''); setProbe(null);
    optimizationGeneration.current += 1; optimizationLock.current = false; optimizationTask.reset();
    setOptimization(null); setOptimizationResult(null); setOptimizationError(''); setPreviewOptimization(false);
    const inputSnapshot = structuredClone(project); const generation = ++runGeneration.current;
    const completed = await calculation.start({
      submit: () => api.submit(inputSnapshot),
      load: async (current, signal) => {
        const [data, experiment] = await Promise.all([api.result(current.experimentId!, signal), api.experiment(current.experimentId!, signal)]);
        if (experiment.kind !== 'simulation' || experiment.status !== 'succeeded') throw new Error('返回实验类型不是成功仿真，不能用作优化基准。');
        return { data, experiment };
      },
    });
    if (!completed || generation !== runGeneration.current) return;
    setResult(completed.data); setResultSource(inputSnapshot); setBaselineExperiment(completed.experiment); setBaselineResult(completed.data); setError(''); refreshExperiments();
  };
  const cancel = () => calculation.cancel();

  const startOptimization = async (settings: OptimizationRequest) => {
    if (!project || !baselineExperiment || !baselineResult || !isCurrentSimulationBaseline(project, baselineExperiment) || errors.length || invalidDrafts.size || active || optimizationLock.current) return;
    optimizationLock.current = true; const generation = ++optimizationGeneration.current;
    const projectId = project.id, baselineId = baselineExperiment.id;
    setOptimization(null); setOptimizationResult(null); setOptimizationError(''); setPreviewOptimization(false);
    try {
      const completed = await optimizationTask.start({
        submit: () => api.submitOptimization({ ...settings, baselineId }),
        load: async (current, signal) => {
          const [experiment, value] = await Promise.all([api.experiment(current.experimentId!, signal), api.optimizationResult(current.experimentId!, signal)]);
          if (experiment.kind !== 'optimization' || experiment.baselineId !== baselineId) throw new Error('优化返回的基准记录不一致');
          return { experiment, value };
        },
      });
      if (!completed || generation !== optimizationGeneration.current || editor.getCurrentState().project?.id !== projectId) return;
      setOptimization(completed.experiment); setOptimizationResult(completed.value); setOptimizationError(''); refreshExperiments();
    } finally { if (generation === optimizationGeneration.current) optimizationLock.current = false; }
  };
  const cancelOptimization = () => optimizationTask.cancel();

  const picked = project && selected ? selected.kind === 'building' ? project.scene.buildings.find(item => item.id === selected.id) : selected.kind === 'station' ? project.scene.stations.find(item => item.id === selected.id) : project.scene.candidates.find(item => item.id === selected.id) : undefined;
  const active = submitting || Boolean(job && ['queued', 'running'].includes(job.status));
  const inputBlocked = errors.length > 0 || invalidDrafts.size > 0;
  const baselineCurrent = Boolean(project && baselineExperiment && isCurrentSimulationBaseline(project, baselineExperiment));
  const canRestore = Boolean(project && restoreRecord && restoreRecord.projectId === project.id);
  const canApply = Boolean(project && optimizationResult && baselineCurrent && optimization?.baselineId === baselineExperiment?.id && optimizationResult.feasible && !inputBlocked && !active && !optimizationSubmitting && !canRestore);
  const applyDisabledReason = !optimizationResult ? '请先完成优化。' : !baselineCurrent ? '当前工程已偏离基准仿真，不能应用旧方案。' : !optimizationResult.feasible ? '优化结果未满足部署约束，不能应用。' : inputBlocked ? '请先修正工程表单错误。' : canRestore ? '请先恢复原站点，再应用另一份方案。' : active ? '仿真运行期间不能应用。' : '';
  const applyOptimization = () => {
    if (!project || !optimizationResult || !canApply) return;
    setRestoreRecord({ projectId: project.id, stations: structuredClone(project.scene.stations) });
    editor.edit(current => applyStationsToProject(current, optimizationResult.stations));
    setSelected(null); setPreviewOptimization(false); setProbe(null); setError('');
  };
  const applyCalibration = async (record: CalibrationRecord): Promise<boolean> => {
    const captured = editor.getCurrentState();
    if (!captured.project || captured.hasPendingDraft || !sameSimulationInputs(captured.project, record.projectSnapshot)) return false;
    const check = await api.verifyCalibration(record.calibrationId, captured.project);
    const current = editor.getCurrentState();
    if (!check.matches) throw new Error('当前物理输入已变化，请重新预览校准。');
    if (current.sessionKey !== captured.sessionKey || current.sequence !== captured.sequence || current.hasPendingDraft) throw new Error('核验期间工程或表单已变化，校准未应用，请重新预览。');
    editor.edit(value => ({ ...value, radioConfig: { ...value.radioConfig, pathLossExponent: record.fit.fittedExponent } }));
    setProbe(null);
    return true;
  };
  const restoreOriginalStations = () => {
    if (!project || !restoreRecord || restoreRecord.projectId !== project.id) return;
    editor.edit(current => restoreStationsToProject(current, restoreRecord.stations));
    setRestoreRecord(null); setSelected(null); setProbe(null); setError('');
  };
  const downloadDraft = () => {
    const data = editor.exportDraftJson(); if (!data) return;
    downloadJson(data, project?.name);
  };
  if (loading) return <main className="loading">正在连接本地仿真服务…</main>;
  if (!project) return <main className="loading">{error || '尚无项目'} <button onClick={() => selectProject(emptyProject(), false)}>新建空项目</button></main>;

  return <DraftValidity.Provider value={draftRegistry}><div className="app-shell">
    <header className="topbar">
      <div className="brand"><div className="brand-mark">RF</div><div><strong>无线网络规划工作台</strong><small>三维无线网络覆盖仿真与基站部署优化软件 · V1.1</small></div></div>
      <div className="project-title"><input aria-label="项目名称" value={project.name} onChange={e => patchProject(p => ({ ...p, name: e.target.value }))} /><span className={dirty ? 'save-state dirty' : 'save-state'}>{dirty ? '未保存' : persisted ? '已保存' : '示例模板'}</span></div>
      <nav className="main-nav" aria-label="工作区"><button className={workspace === 'scene' ? 'active' : ''} aria-pressed={workspace === 'scene'} onClick={() => setWorkspace('scene')}>场景</button><button className={workspace === 'analysis' ? 'active' : ''} aria-pressed={workspace === 'analysis'} onClick={() => setWorkspace('analysis')}>分析</button><button className={workspace === 'optimization' ? 'active' : ''} aria-pressed={workspace === 'optimization'} onClick={() => setWorkspace('optimization')}>优化</button><button className={workspace === 'experiments' ? 'active' : ''} aria-pressed={workspace === 'experiments'} onClick={() => { setWorkspace('experiments'); void refreshExperiments(); }}>实验</button></nav>
      <button ref={helpTrigger} className="help-trigger" aria-label="帮助与说明" title="帮助与说明" onClick={openHelp}>?</button>
    <div className="project-actions-wrap"><button className="button secondary" onClick={() => setOpening(v => !v)}>打开</button><ProjectActions project={project} disabled={inputBlocked} onSave={save} onCopy={() => { void requestTransition(() => api.create(projectBody(project, `${project.name} 副本`)), { wasSaved: true, after: () => { void refreshSaved(); } }); }} onImport={file => { void requestTransition(async () => { const parsed: unknown = JSON.parse(await file.text()); return api.importProject(parsed); }, { wasSaved: true, after: () => { void refreshSaved(); } }); }} onError={setError}/></div>
      <button className="button primary run-top" onClick={run} disabled={active || inputBlocked}>{active ? '仿真运行中…' : '运行仿真'}</button>
      <div className="editor-history-controls" aria-label="编辑历史"><button type="button" onClick={editor.undo} disabled={!editor.canUndo} aria-label="撤销">撤销</button><button type="button" onClick={editor.redo} disabled={!editor.canRedo} aria-label="重做">重做</button></div>
    </header>
    {editor.writerConflict && <div className="editor-storage-warning" role="alert">另一个标签页正在编辑此工程。为避免覆盖，当前标签页已停止写入本地草稿。<button type="button" onClick={() => downloadDraft()}>导出草稿 JSON</button></div>}
    {editor.storageState && !editor.storageState.ok && <div className="editor-storage-warning" role="alert">本地草稿无法保存，当前内存中的编辑仍可导出。<button type="button" onClick={() => downloadDraft()}>导出草稿 JSON</button></div>}
    {historySnapshotSource && <div className="history-source-banner" role="status">当前工程是实验 <code>{historySnapshotSource}</code> 的不可变输入副本；保存时将创建一个新工程。</div>}
    {opening && <div className="open-popover"><div className="panel-heading"><strong>打开项目</strong><button onClick={() => setOpening(false)} aria-label="关闭打开项目面板">×</button></div><div className="example-list">{examples.map(example => <button key={example.id} onClick={() => { void requestTransition(() => api.example(example.id), { after: () => setOpening(false) }); }}><b>{example.name}</b><span>合成示例 · {example.description}</span></button>)}</div><div className="popover-divider">已保存项目</div>{saved.length ? saved.map(item => <button className="saved-row" key={item.id} onClick={() => void openSaved(item.id)}>{item.name}<span>修订 {item.revision}</span></button>) : <p className="muted small">还没有保存的项目</p>}</div>}
    <div className="workspace">
      <aside className="left-panel panel">
        <div className="panel-heading"><div><span className="eyebrow">项目场景</span><h2>对象与图层</h2></div><button className="icon-button" title="新建空项目" aria-label="新建空项目" onClick={() => { void requestTransition(async () => emptyProject()); }}>＋</button></div>
        <div className="tree-section"><div className="tree-label">建筑 <span>{project.scene.buildings.length}</span></div>{project.scene.buildings.map((building, index) => <button key={building.id} className={`tree-row ${selected?.kind === 'building' && selected.id === building.id ? 'selected' : ''}`} onClick={() => setSelected({ kind: 'building', id: building.id })}><i className="building-glyph"/><span>{building.name || `建筑 ${index + 1}`}</span><small>{Math.round(building.heightM)}m</small></button>)}</div>
        <div className="tree-section"><div className="tree-label">基站 <span>{project.scene.stations.length}</span></div>{project.scene.stations.map((station, index) => <button key={station.id} className={`tree-row ${selected?.kind === 'station' && selected.id === station.id ? 'selected' : ''}`} onClick={() => setSelected({ kind: 'station', id: station.id })}><i className="station-glyph"/><span>{station.name || `基站 ${index + 1}`}</span><small>{station.enabled ? '启用' : '停用'}</small></button>)}</div>
        <div className="tree-section"><div className="tree-label">候选站点 <span>{project.scene.candidates.length}</span></div>{project.scene.candidates.map(candidate => <button key={candidate.id} className={`tree-row ${selected?.kind === 'candidate' && selected.id === candidate.id ? 'selected' : ''}`} onClick={() => setSelected({ kind: 'candidate', id: candidate.id })}><i className="candidate-glyph"/><span>{candidate.name}</span></button>)}</div>
        <div className="left-footer"><span className="status-dot"/>本地计算服务</div>
      </aside>
      <main className={`center-column ${workspace === 'optimization' ? 'optimization-center' : ''} ${workspace === 'experiments' ? 'experiment-center' : ''}`}>
        {workspace === 'optimization' ? <OptimizationPanel project={project} baseline={baselineExperiment} baselineResult={baselineResult} baselineCurrent={baselineCurrent} optimization={optimization} result={optimizationResult} job={optimizationJob} submitting={optimizationSubmitting} error={optimizationError || optimizationTask.error} canApply={canApply} applyDisabledReason={applyDisabledReason} canRestore={canRestore} preview={previewOptimization} inputBlocked={inputBlocked} simulationActive={active} onStart={startOptimization} onCancel={cancelOptimization} onApply={applyOptimization} onRestore={restoreOriginalStations} onPreview={setPreviewOptimization}/>
          : workspace === 'experiments' ? <ExperimentPanel projectId={project.id} records={experimentRecords} scope={experiments.scope} kind={experiments.kind} pageNumber={experiments.pageNumber} nextCursor={experiments.nextCursor} snapshotAt={experiments.snapshotAt} onScopeChange={experiments.setScope} onKindChange={experiments.setKind} onNextPage={() => void experiments.nextPage()} onPreviousPage={() => void experiments.previousPage()} selected={selectedExperiment} selectedResult={selectedExperimentResult} loading={experimentListLoading} detailLoading={experimentDetailLoading} onRetry={() => void experiments.retry()} error={experimentError} onRefresh={refreshExperimentPanel} onSelect={id => void selectExperiment(id)} onLoadSnapshot={loadExperimentSnapshot} onExport={(id, format) => void exportExperiment(id, format)}/>
            : workspace === 'analysis' ? <AnalysisPanel key={editor.getSessionKey()} project={project} sessionKey={editor.getSessionKey()} hasPendingDraft={editor.hasPendingDraft || errors.length > 0} onApplyCalibration={applyCalibration}/>
            : <>
        <div className="canvas-toolbar"><div className="view-label"><span className="live-dot"/>三维场景 <span className="view-subtitle">{project.scene.widthM} × {project.scene.heightM} m · 接收平面 {project.radioConfig.receiverHeightM} m</span></div><div className="view-actions"><button aria-pressed={editMode} onClick={() => setEditMode(value => !value)}>{editMode ? '退出编辑' : '编辑模式'}</button><button onClick={() => { setTopView(true); setCameraRevision(v => v + 1); }}>俯视</button><button onClick={() => { setTopView(false); setCameraRevision(v => v + 1); }}>复位视角</button></div></div>
        <div className="layer-toolbar" aria-label="场景图层"><span>图层仅影响显示，不改变仿真计算</span>{([['building', '建筑'], ['station', '基站'], ['candidate', '候选站点'], ['heatmap', '热力图']] as const).map(([key, label]) => <label key={key}><input type="checkbox" checked={layers[key]} onChange={event => setLayers(value => ({ ...value, [key]: event.target.checked }))}/>{label}</label>)}</div>
        <SceneView projectKey={editor.getSessionKey()} project={project} result={stale ? null : result} metric={metric} selected={selected} onSelect={selectSceneObject} onProbe={recordProbe} onMove={moveSceneObject} editMode={editMode} topView={topView} cameraRevision={cameraRevision} layers={layers}/>
        <div className="canvas-overlay"><div className="compass" aria-label="北向指示，箭头随视角旋转" title="北向随视角旋转"><span>N</span><i className="north-arrow">↑</i></div><div className="scale"><span className="scale-meterline"/><span className="scale-label">— m</span></div><div className="axis-labels" aria-label="业务坐标轴方向：东为正 X，北为正 Y，高为正 Z">东 +X · 北 +Y · 高 +Z</div></div>
        {result && !stale && layers.heatmap && metric !== 'coverageClass' && <div className="legend"><div className="legend-top"><b>{metricLabels[metric]}</b><span>{metricRanges[metric].unit} · 固定范围</span></div><div className="legend-gradient" style={{ background: `linear-gradient(90deg in srgb, ${heatmapLegendStops.map(stop => `${stop.color} ${stop.position}`).join(', ')})` }}/><div className="legend-values"><span>{metricRanges[metric].min}</span><span>{metric === 'rateUpperBoundBps' ? 'Mbps' : metricRanges[metric].unit}</span><span>{metric === 'rateUpperBoundBps' ? '200' : metricRanges[metric].max}</span></div><div className="mask-label"><i/>室内接收点已排除</div><div className="mask-label"><i className="undefined-swatch"/>无定义值（如无有效服务站）</div></div>}
        {result && !stale && layers.heatmap && metric === 'coverageClass' && <div className="legend" style={{ top: 110, bottom: 'auto', width: 190 }} aria-label="盲区诊断图例"><b>模型门限分类</b>{(Object.keys(diagnosticSpecs) as CoverageClass[]).map(key => <div key={key} style={{ display: 'flex', gap: 6, marginTop: 5 }}><i style={{ background: diagnosticSpecs[key].color, width: 10, height: 10 }}/><span>{diagnosticSpecs[key].label}</span></div>)}<small>旧实验缺分类时显示无定义值；不推断现场原因。</small></div>}
        {result && stale && <div className="stale-map-note">历史热力图已隐藏，避免与当前场景混淆</div>}
        <section className="analysis-strip"><div className="strip-heading"><div><span className="eyebrow">运行与结果</span><strong>{result ? stale ? '历史快照 · 当前输入已变化' : '仿真结果' : '等待运行'}</strong></div>{result && <div className="metric-tabs" aria-label="热力图指标">{(['rxDbm', 'sinrDb', 'rateUpperBoundBps', 'coverageClass'] as Metric[]).map(key => <button key={key} aria-pressed={metric === key} className={metric === key ? 'chosen' : ''} onClick={() => setMetric(key)}>{metricLabels[key]}</button>)}</div>}</div>
          {active && <div className="job-line"><span className="spinner"/><span>{job?.status === 'succeeded' ? '正在读取结果' : job?.stage || '正在排队'} · {Math.round((job?.progress ?? 0) * 100)}%</span><progress max="1" value={job?.progress ?? 0}/>{(!job || ['queued', 'running'].includes(job.status)) && <button onClick={cancel}>取消</button>}</div>}
        {(error || calculation.error) && <div className="error-banner" role="alert">{error || calculation.error}{revisionConflict && <span className="revision-conflict-actions"><button type="button" onClick={() => void saveConflictAsCopy()} disabled={inputBlocked || editor.hasPendingDraft}>另存为新工程</button><button type="button" onClick={() => { if (project.id) void requestTransition(() => api.project(project.id), { wasSaved: true }); }} disabled={!project.id}>重新读取服务器版本</button></span>}{job?.status === 'failed' && <button onClick={run}>重试</button>}</div>}
          {result ? <div className="stats-row"><Stat label="覆盖率" value={result.stats.coverageRatio == null ? '无有效点' : `${compact(result.stats.coverageRatio * 100)}%`} sub={`${compact(result.stats.coveredAreaM2, 0)} / ${compact(result.stats.validAreaM2, 0)} m²`}/><Stat label="接收功率 P10" value={`${compact(result.stats.rxP10Dbm)} dBm`}/><Stat label="SINR P10" value={`${compact(result.stats.sinrP10Db)} dB`}/><Stat label="速率上界 P50" value={`${compact(result.stats.rateP50Bps == null ? null : result.stats.rateP50Bps / 1e6)} Mbps`}/><Stat label="有效网格" value={result.stats.validPointCount.toLocaleString()} sub={`${result.grid.stepM} m 网格`}/><Stat label="探针" value={probe ? `${compact(probe.rxDbm)} dBm` : '双击热力网格'} sub={probe ? `SINR ${compact(probe.sinrDb)} dB · ${probe.servingStationId ?? '无服务站'} · ${diagnosticLabel(probe.coverageClass)}` : '读取真实计算点'}/></div> : <div className="empty-result">运行仿真后，真实网格热力图和统计指标会显示在这里。模型：{project.radioConfig.model === 'free-space' ? '自由空间基线' : '对数距离 + 建筑遮挡'}</div>}
          {result && <details aria-label="盲区面积统计" style={{ maxHeight: 180, overflow: 'auto', marginTop: 8 }}><summary>盲区面积统计 · 模型门限诊断</summary>{result.stats.blindSpots ? <><p>读取保存的 {result.stats.blindSpots.analysisVersion}；建筑掩膜不计入有效分母，分类不证明现场原因。</p><table className="comparison-table"><thead><tr><th>类别</th><th>面积 m²</th><th>点数</th><th>有效面积占比</th></tr></thead><tbody>{(Object.keys(diagnosticSpecs) as CoverageClass[]).map(key => { const row = result.stats.blindSpots?.classes[key]; return <tr key={key}><th>{diagnosticSpecs[key].label}</th><td>{compact(row?.areaM2 ?? null, 3)}</td><td>{row?.pointCount ?? '历史结果未提供'}</td><td>{row?.ratio == null ? '无有效分母' : `${compact(row.ratio * 100)}%`}</td></tr>; })}</tbody></table></> : <p>历史结果未提供盲区分类。</p>}</details>}
        </section>
        </>}
      </main>
      <EditorPanel project={project} selected={selected} entity={picked} errors={errors} onCreate={onCreateEntity} onCopy={onCopyEntity} onDelete={onDeleteEntity} onClearSelection={() => setSelected(null)} onRun={run} onPatch={onPatchEntity} onRadioChange={updateRadio}/>
    </div>
    <EditorDialogs transitionOpen={transitionOpen} transitionBusy={transitionBusy} transitionError={transitionError} onSaveAndContinue={() => void saveAndContinue()} onDiscardAndContinue={discardAndContinue} onCancelTransition={cancelTransition} recoveryOpen={Boolean(editor.recovery)} recoveryMessage={editor.recovery?.message ?? ''} recoveryOldRevision={editor.recovery?.status === 'old-revision'} canRestore={Boolean(editor.recovery?.value)} onRestoreDraft={() => editor.restoreDraft(editor.recovery?.status === 'old-revision')} onExportDraft={() => downloadJson(editor.exportRecoveryJson(), project?.name)} onDismissRecovery={editor.dismissRecovery}/>
    <HelpDialog open={helpOpen} page={helpPage} helpDocument={helpDocument} loading={helpLoading} error={helpError} onSelect={page => void loadHelpPage(page)} onClose={closeHelp} onRetry={() => void loadHelpPage(helpPage)}/>
  </div></DraftValidity.Provider>;
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) { return <div className="stat"><span>{label}</span><strong>{value}</strong>{sub && <small>{sub}</small>}</div>; }
function downloadJson(data: string, name = '工程') { const url = URL.createObjectURL(new Blob([data], { type: 'application/json;charset=utf-8' })); const link = document.createElement('a'); link.href = url; link.download = `${name.replace(/[\\/:*?"<>|]/g, '_')}-本地草稿.json`; link.click(); window.setTimeout(() => URL.revokeObjectURL(url), 1000); }
