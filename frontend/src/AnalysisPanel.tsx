import { useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { api } from './api';
import { OptimizationMap, type ComparisonMetric } from './OptimizationMap';
import {
  AnalysisRunError, canApplyCalibration, parseAnalysisThresholds, parseCalibrationOptions, parseConvergenceSteps,
  parseHeightLevels, parseMeasurementFile, runLayerAnalysis, type AnalysisKind, type LayerResult,
} from './analysisWorkflow';
import type { AnalysisGroup, CalibrationRecord, CalibrationSummary, Project } from './types';
import './analysisPanel.css';

type Props = {
  project: Project;
  sessionKey: string;
  hasPendingDraft: boolean;
  onApplyCalibration: (record: CalibrationRecord) => Promise<boolean>;
};

const compact = (value: number | null | undefined, digits = 3) => value == null || !Number.isFinite(value) ? '—' : value.toLocaleString('zh-CN', { maximumFractionDigits: digits });
const coverage = (value: number | null) => value == null ? '无有效点' : `${compact(value * 100, 3)}%`;
const area = (value: number) => `${compact(value)} m²`;
const DEFAULT_THRESHOLDS = { coverageDifferencePp: '0.5', validAreaDifferenceRatio: '0.005' };

function displayError(error: unknown): string { return error instanceof Error ? error.message : '请求失败，请稍后重试。'; }
function groupExportUrl(id: string) { return `/api/analysis-groups/${encodeURIComponent(id)}/export`; }

export function AnalysisPanel({ project, sessionKey, hasPendingDraft, onApplyCalibration }: Props) {
  const [kind, setKind] = useState<AnalysisKind>('convergence');
  const [gridSteps, setGridSteps] = useState(['20', '10']);
  const [heightLevels, setHeightLevels] = useState([String(project.radioConfig.receiverHeightM), '10']);
  const [thresholdRaw, setThresholdRaw] = useState(DEFAULT_THRESHOLDS);
  const [layers, setLayers] = useState<LayerResult[]>([]);
  const [group, setGroup] = useState<AnalysisGroup | null>(null);
  const [groupList, setGroupList] = useState<{ id: string; kind: AnalysisKind; createdAt: string; analysisVersion: string; converged: boolean | null; layerCount: number }[]>([]);
  const [selectedStoredGroup, setSelectedStoredGroup] = useState<AnalysisGroup | null>(null);
  const [calibrationList, setCalibrationList] = useState<CalibrationSummary[]>([]);
  const [calibration, setCalibration] = useState<CalibrationRecord | null>(null);
  const [recordSessionKey, setRecordSessionKey] = useState('');
  const [metric, setMetric] = useState<ComparisonMetric>('rxDbm');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [completedValues, setCompletedValues] = useState<number[]>([]);
  const [activeValue, setActiveValue] = useState<number | null>(null);
  const [source, setSource] = useState<'' | 'synthetic' | 'field'>('');
  const [seedRaw, setSeedRaw] = useState('0');
  const [validationFractionRaw, setValidationFractionRaw] = useState('0.25');
  const [fileMeasurements, setFileMeasurements] = useState<import('./types').Measurement[] | null>(null);
  const [fileError, setFileError] = useState('');
  const [fileName, setFileName] = useState('');
  const [applying, setApplying] = useState(false);
  const controllerRef = useRef<AbortController | null>(null);
  const generationRef = useRef(0);
  const sessionRef = useRef(sessionKey);

  const levelsRaw = kind === 'convergence' ? gridSteps : heightLevels;
  const parsedLevels = useMemo(() => kind === 'convergence' ? parseConvergenceSteps(gridSteps, project) : parseHeightLevels(heightLevels, project), [kind, gridSteps, heightLevels, project]);
  const parsedThresholds = useMemo(() => parseAnalysisThresholds(thresholdRaw), [thresholdRaw]);
  const parsedCalibrationOptions = useMemo(() => parseCalibrationOptions({ seed: seedRaw, validationFraction: validationFractionRaw }), [seedRaw, validationFractionRaw]);
  const applyGate = calibration ? canApplyCalibration({ currentProject: project, currentSessionKey: sessionKey,
    recordSessionKey, hasPendingDraft, busy: busy || applying, record: calibration }) : { allowed: false, reason: '请先完成校准预览。' };

  useEffect(() => {
    generationRef.current += 1;
    controllerRef.current?.abort();
    controllerRef.current = null;
    sessionRef.current = sessionKey;
    setBusy(false); setApplying(false); setError(''); setNotice('');
    setLayers([]); setGroup(null); setSelectedStoredGroup(null); setCalibration(null); setRecordSessionKey('');
    setCompletedValues([]); setFileMeasurements(null); setFileError(''); setFileName('');
    const requestGeneration = generationRef.current;
    Promise.allSettled([api.analysisGroups(), api.calibrations()]).then(([groups, calibrations]) => {
      if (generationRef.current !== requestGeneration || sessionRef.current !== sessionKey) return;
      if (groups.status === 'fulfilled') setGroupList(groups.value);
      if (calibrations.status === 'fulfilled') setCalibrationList(calibrations.value);
    });
    return () => {
      generationRef.current += 1;
      controllerRef.current?.abort();
    };
  }, [project.id, sessionKey]);

  const activeProject = () => structuredClone(project);
  const updateLevel = (index: number, value: string) => {
    const setter = kind === 'convergence' ? setGridSteps : setHeightLevels;
    setter(current => current.map((item, itemIndex) => itemIndex === index ? value : item));
  };
  const addLevel = () => {
    if (levelsRaw.length >= 8) return;
    if (kind === 'convergence') setGridSteps(current => [...current, String(Math.max(0.5, Number(current[current.length - 1] || 10) / 2))]);
    else setHeightLevels(current => [...current, String(Math.min(500, Number(current[current.length - 1] || 10) + 5))]);
  };
  const removeLevel = (index: number) => {
    if (levelsRaw.length <= 2) return;
    if (kind === 'convergence') setGridSteps(current => current.filter((_, itemIndex) => itemIndex !== index));
    else setHeightLevels(current => current.filter((_, itemIndex) => itemIndex !== index));
  };

  const startAnalysis = async (event: FormEvent) => {
    event.preventDefault();
    setError(''); setNotice('');
    if (hasPendingDraft) { setError('请先保存或撤销未提交的表单值，再开始分析。'); return; }
    if (!parsedLevels.ok) { setError(parsedLevels.error); return; }
    if (!parsedThresholds.ok) { setError(parsedThresholds.error); return; }
    const capturedProject = activeProject();
    const capturedSession = sessionKey;
    const generation = ++generationRef.current;
    const controller = new AbortController();
    controllerRef.current?.abort(); controllerRef.current = controller;
    setBusy(true); setLayers([]); setGroup(null); setSelectedStoredGroup(null); setCompletedValues([]);
    try {
      const completed = await runLayerAnalysis({ kind, project: capturedProject, levels: parsedLevels.values,
        thresholds: parsedThresholds.values, api, signal: controller.signal,
        onLayer: (value, status) => {
          if (generationRef.current !== generation || sessionRef.current !== capturedSession) return;
          setActiveValue(status === 'running' ? value : null);
          if (status === 'complete') setCompletedValues(current => [...current, value]);
        } });
      if (generationRef.current !== generation || sessionRef.current !== capturedSession) return;
      setLayers(completed.layers); setGroup(completed.group);
      setNotice('分析组已由服务端保存；各层均为独立的不可变仿真实验。');
      setGroupList(current => [
        { id: completed.group.id, kind: completed.group.kind, createdAt: completed.group.createdAt,
          analysisVersion: completed.group.analysisVersion, converged: completed.group.converged, layerCount: completed.group.layers.length },
        ...current.filter(item => item.id !== completed.group.id),
      ]);
    } catch (failure) {
      if (generationRef.current !== generation || sessionRef.current !== capturedSession) return;
      const partial = (failure as { partialLayers?: LayerResult[] }).partialLayers;
      if (partial) setLayers(partial);
      setError(displayError(failure));
      setNotice(failure instanceof AnalysisRunError && failure.groupStatusUnknown
        ? '分析组请求已超时，保存状态未知。请先检查已保存分析组；当前不能宣称收敛。'
        : '未创建分析组；已成功的单层仿真实验仍保留为历史记录。');
    } finally {
      if (generationRef.current === generation && sessionRef.current === capturedSession) { setBusy(false); setActiveValue(null); }
    }
  };

  const cancelAnalysis = async () => {
    controllerRef.current?.abort();
    setNotice('正在取消当前分析任务…');
  };

  const selectStoredGroup = async (id: string) => {
    const generation = ++generationRef.current;
    const controller = new AbortController(); controllerRef.current?.abort(); controllerRef.current = controller;
    setError(''); setNotice('正在读取已保存的分析组…');
    try {
      const saved = await api.analysisGroup(id);
      const storedLayers = await Promise.all(saved.layers.map(async layer => {
        const experiment = await api.experiment(layer.experimentId, controller.signal);
        if (experiment.kind !== 'simulation' || experiment.status !== 'succeeded') throw new Error(`实验 ${layer.experimentId} 不是成功仿真记录。`);
        const result = await api.result(layer.experimentId, controller.signal);
        return { value: saved.kind === 'convergence' ? layer.gridStepM : layer.receiverHeightM, project: experiment.inputSnapshot, experiment, result };
      }));
      if (generationRef.current !== generation || sessionRef.current !== sessionKey) return;
      setSelectedStoredGroup(saved); setGroup(null); setLayers(storedLayers); setNotice('已读取不可变分析组及其各层仿真记录。');
    } catch (failure) { if (generationRef.current === generation) setError(displayError(failure)); }
  };

  const selectCalibration = async (id: string) => {
    const generation = ++generationRef.current;
    const controller = new AbortController(); controllerRef.current?.abort(); controllerRef.current = controller;
    setError(''); setNotice('正在读取校准记录…');
    try {
      const saved = await api.calibration(id);
      if (generationRef.current !== generation || sessionRef.current !== sessionKey) return;
      setCalibration(saved); setRecordSessionKey(sessionKey); setNotice('已读取校准记录；应用前仍需通过当前输入核验。');
    } catch (failure) { if (generationRef.current === generation) setError(displayError(failure)); }
  };

  const onFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const generation = ++generationRef.current;
    controllerRef.current?.abort();
    setFileError(''); setFileMeasurements(null); setFileName('');
    const file = event.target.files?.[0];
    if (!file) return;
    setFileName(file.name);
    if (file.size > 2 * 1024 * 1024) { setFileError('文件不能超过 2 MiB。'); event.target.value = ''; return; }
    try {
      const text = await file.text();
      if (generationRef.current !== generation || sessionRef.current !== sessionKey) return;
      const parsed = parseMeasurementFile(file.name, text, file.size);
      if (!parsed.ok) { setFileError(parsed.error); return; }
      if (parsed.values.format === 'json') setFileMeasurements(parsed.values.measurements);
      else {
        if (hasPendingDraft) { setFileError('请先保存或撤销未提交的表单值，再导入测量。'); return; }
        const captured = activeProject();
        const capturedSession = sessionKey;
        const controller = new AbortController(); controllerRef.current?.abort(); controllerRef.current = controller;
        setBusy(true);
        try {
          const imported = await api.importMeasurements({ project: captured, csv: parsed.values.csv }, controller.signal);
          if (generationRef.current !== generation || sessionRef.current !== capturedSession) return;
          setFileMeasurements(imported.measurements);
          setNotice(`CSV 已由服务端解析：${imported.rowCount.toLocaleString('zh-CN')} 行。`);
        } catch (failure) {
          if (generationRef.current === generation && sessionRef.current === capturedSession) setFileError(displayError(failure));
        } finally { if (generationRef.current === generation && sessionRef.current === capturedSession) setBusy(false); }
      }
    } catch (failure) { if (generationRef.current === generation && sessionRef.current === sessionKey) setFileError(displayError(failure)); }
  };

  const previewCalibration = async (event: FormEvent) => {
    event.preventDefault(); setError(''); setNotice('');
    if (hasPendingDraft) { setError('请先保存或撤销未提交的表单值，再预览校准。'); return; }
    if (!source) { setError('请选择数据来源。合成数据不会被推定为现场观测。'); return; }
    if (!fileMeasurements?.length) { setError('请先导入有效的 CSV 或 JSON 观测文件。'); return; }
    if (!parsedCalibrationOptions.ok) { setError(parsedCalibrationOptions.error); return; }
    if (project.radioConfig.model !== 'log-distance') { setError('当前模型不支持校准；请切换到对数距离模型。'); return; }
    const capturedProject = activeProject(); const capturedSession = sessionKey;
    const generation = ++generationRef.current; const controller = new AbortController();
    controllerRef.current?.abort(); controllerRef.current = controller; setBusy(true);
    try {
      const record = await api.previewCalibration({ project: capturedProject, measurements: fileMeasurements,
        seed: parsedCalibrationOptions.values.seed, validationFraction: parsedCalibrationOptions.values.validationFraction,
        synthetic: source === 'synthetic' }, controller.signal);
      if (generationRef.current !== generation || sessionRef.current !== capturedSession) return;
      setCalibration(record); setRecordSessionKey(capturedSession);
      const records = await api.calibrations();
      if (generationRef.current !== generation || sessionRef.current !== capturedSession) return;
      setCalibrationList(records);
      setNotice(record.synthetic ? '合成软件测试数据校准预览完成；这不代表现场准确度验证。' : '现场观测校准预览完成；现场准确度仍标记为未验证。');
    } catch (failure) { if (generationRef.current === generation && sessionRef.current === capturedSession) setError(displayError(failure)); }
    finally { if (generationRef.current === generation && sessionRef.current === capturedSession) setBusy(false); }
  };

  const downloadTemplate = async () => {
    setError('');
    try {
      const response = await fetch('/api/calibrations/template');
      if (!response.ok) throw new Error(`模板下载失败（${response.status}）。`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob); const anchor = document.createElement('a');
      anchor.href = url; anchor.download = 'calibration-template.csv'; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 0);
    } catch (failure) { setError(displayError(failure)); }
  };

  const exportCalibration = () => {
    if (!calibration) return;
    const blob = new Blob([JSON.stringify(calibration, null, 2)], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob); const anchor = document.createElement('a');
    anchor.href = url; anchor.download = `${calibration.calibrationId}.json`; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 0);
  };

  const applyCalibration = async () => {
    if (!calibration || !applyGate.allowed || hasPendingDraft || busy || applying) return;
    const capturedSession = sessionKey; const generation = generationRef.current;
    setApplying(true); setError('');
    try {
      const applied = await onApplyCalibration(calibration);
      if (generationRef.current !== generation || sessionRef.current !== capturedSession) return;
      if (!applied) setError('校准未应用：当前输入核验失败或编辑事务未完成。');
      else setNotice(`已通过可撤销编辑应用校准参数。来源记录 ${calibration.calibrationId}。`);
    } catch (failure) { if (generationRef.current === generation) setError(displayError(failure)); }
    finally { if (generationRef.current === generation) setApplying(false); }
  };

  const saveGroup = group ?? selectedStoredGroup;
  const currentGroupDiffs = saveGroup?.adjacentDifferences ?? [];

  return <section className="analysis-panel" aria-label="诊断与校准工作区">
    <header className="analysis-panel__header">
      <div><span className="analysis-eyebrow">独立实验 · 不修改当前工程</span><h1>诊断与校准</h1>
        <p>分析使用当前工程快照。诊断值来自仿真引擎；它们用于比较模型结果，不能单独证明现场原因。</p></div>
      <span className="analysis-badge">输入会话 {sessionKey.slice(0, 10) || '未标识'}</span>
    </header>

    {hasPendingDraft && <p className="analysis-pending" role="status">当前工程有未提交的表单值。为保证分析使用完整输入，提交诊断或校准前请先保存或撤销这些草稿。</p>}
    {error && <div className="analysis-message analysis-message--error" role="alert">{error}</div>}
    {notice && <div className="analysis-message" role="status">{notice}</div>}

    <section className="analysis-card" aria-labelledby="analysis-layers-title">
      <div className="analysis-card__heading"><div><span className="analysis-eyebrow">不可变仿真分组</span><h2 id="analysis-layers-title">网格收敛与多高度</h2></div>
        {busy && <button className="analysis-button analysis-button--secondary" type="button" onClick={cancelAnalysis}>取消当前分析</button>}</div>
      <div className="analysis-tabs" role="group" aria-label="诊断类型">
        <button type="button" disabled={busy || applying} aria-pressed={kind === 'convergence'} onClick={() => { setKind('convergence'); setError(''); }}>网格收敛</button>
        <button type="button" disabled={busy || applying} aria-pressed={kind === 'height'} onClick={() => { setKind('height'); setError(''); }}>多高度</button>
      </div>
      <p className="analysis-lock">公共输入固定：场景尺寸、建筑、站点、候选站点、频率、带宽、天线、门限与传播模型。仅按所选类型改变网格步长或接收绝对高度。每个成功档位保存为独立仿真实验。</p>
      <form className="analysis-form" onSubmit={startAnalysis}>
        <fieldset disabled={busy || applying || hasPendingDraft}>
          <legend>{kind === 'convergence' ? '网格步长 (m)' : '接收绝对高度 (m)'}</legend>
          <div className="analysis-levels">
            {levelsRaw.map((value, index) => <label className="analysis-level" key={`${kind}-${index}`}>
              <span>第 {index + 1} 档</span>
              <input aria-label={`${kind === 'convergence' ? '网格步长' : '接收绝对高度'}第${index + 1}档`} aria-invalid={!parsedLevels.ok && parsedLevels.field === index} aria-describedby={!parsedLevels.ok && parsedLevels.field === index ? 'analysis-level-error' : undefined} type="number" min={kind === 'convergence' ? 0.5 : 0} max={kind === 'convergence' ? 500 : 500} step="any" value={value} onChange={event => updateLevel(index, event.target.value)} />
              <button type="button" className="analysis-remove" aria-label={`移除第 ${index + 1} 档`} disabled={levelsRaw.length <= 2} onClick={() => removeLevel(index)}>移除</button>
            </label>)}
          </div>
          {levelsRaw.length < 8 && <button className="analysis-button analysis-button--secondary" type="button" onClick={addLevel}>添加档位</button>}
          <div className="analysis-thresholds">
            <label>覆盖率相邻差门限 (百分点)<input aria-label="覆盖率相邻差门限" aria-invalid={!parsedThresholds.ok && parsedThresholds.field === 0} aria-describedby={!parsedThresholds.ok && parsedThresholds.field === 0 ? 'analysis-threshold-error' : undefined} type="number" min="0" max="100" step="any" value={thresholdRaw.coverageDifferencePp} onChange={event => setThresholdRaw(current => ({ ...current, coverageDifferencePp: event.target.value }))} /></label>
            <label>有效面积相对差门限 (0–1)<input aria-label="有效面积相对差门限" aria-invalid={!parsedThresholds.ok && parsedThresholds.field === 1} aria-describedby={!parsedThresholds.ok && parsedThresholds.field === 1 ? 'analysis-threshold-error' : undefined} type="number" min="0" max="1" step="any" value={thresholdRaw.validAreaDifferenceRatio} onChange={event => setThresholdRaw(current => ({ ...current, validAreaDifferenceRatio: event.target.value }))} /></label>
          </div>
        </fieldset>
        {parsedLevels.ok ? <p className="analysis-hint">各档网格点数：{parsedLevels.values.map(value => { const step = kind === 'convergence' ? value : project.radioConfig.gridStepM; return `${value} m ${kind === 'convergence' ? '网格' : '高度'} → ${(Math.ceil(project.scene.widthM / step) * Math.ceil(project.scene.heightM / step)).toLocaleString('zh-CN')}`; }).join('；')}。上限 100000 点/档。</p> : <p id="analysis-level-error" className="analysis-inline-error" role="alert">{parsedLevels.error}</p>}
        {!parsedThresholds.ok && <p id="analysis-threshold-error" className="analysis-inline-error" role="alert">{parsedThresholds.error}</p>}
        {busy && <p className="analysis-progress" role="status">已完成 {completedValues.length}/{levelsRaw.length} 档；{activeValue == null ? '正在准备下一档' : `正在计算 ${activeValue} ${kind === 'convergence' ? 'm 网格' : 'm 高度'}`}。</p>}
        <button className="analysis-button analysis-button--primary" type="submit" disabled={busy || applying || hasPendingDraft || !parsedLevels.ok || !parsedThresholds.ok}>{busy ? '正在逐档分析…' : '运行诊断'}</button>
      </form>

      {saveGroup && <section className="analysis-result" aria-labelledby="analysis-result-title">
        <div className="analysis-result__heading"><div><h3 id="analysis-result-title">{saveGroup.kind === 'convergence' ? '网格收敛记录' : '多高度记录'}</h3><p>组 {saveGroup.id} · 版本 {saveGroup.analysisVersion || '历史记录未提供'}</p></div>
          <a className="analysis-button analysis-button--secondary" href={groupExportUrl(saveGroup.id)} target="_blank" rel="noreferrer">下载组 JSON</a></div>
        {saveGroup.kind === 'convergence' && <p className="analysis-conclusion" role="status">服务端收敛结论：{saveGroup.converged == null ? '历史记录未提供' : saveGroup.converged ? '达到设定门限' : '未达到设定门限'}。该结论只说明指定输入和模型下的网格敏感性。</p>}
        <div className="analysis-table-wrap"><table className="analysis-table"><caption>{saveGroup.kind === 'convergence' ? '各网格档仿真结果与相邻差异' : '各接收高度独立仿真结果；高度变化不作收敛判定'}</caption>
          <thead><tr><th scope="col">档位</th><th scope="col">高度 (m)</th><th scope="col">步长 (m)</th><th scope="col">覆盖率</th><th scope="col">有效面积</th><th scope="col">输入哈希</th><th scope="col">相邻覆盖差</th><th scope="col">相邻有效面积差</th><th scope="col">收敛</th></tr></thead>
          <tbody>{saveGroup.layers.map((layer, index) => {
            const diff = currentGroupDiffs[index - 1];
            return <tr key={layer.experimentId}><th scope="row">{index + 1}</th><td>{compact(layer.receiverHeightM)}</td><td>{compact(layer.gridStepM)}</td>
              <td>{coverage(layer.stats.coverageRatio)}</td><td>{area(layer.stats.validAreaM2)}</td><td><code title={layer.inputHash}>{layer.inputHash.slice(0, 12)}…</code></td>
              <td>{diff ? diff.coverageDifferencePp == null ? '未定义' : `${compact(diff.coverageDifferencePp)} pp` : '—'}</td>
              <td>{diff ? diff.validAreaDifferenceRatio == null ? '未定义' : compact(diff.validAreaDifferenceRatio) : '—'}</td>
              <td>{saveGroup.kind === 'height' ? '不适用' : diff ? diff.withinThresholds ? '是' : '否' : '—'}</td></tr>;
          })}</tbody>
        </table></div>
        {saveGroup.kind === 'height' && <p className="analysis-hint">多高度档表示不同接收平面。指标按同一固定色标逐层呈现，不按不同网格索引相减。</p>}
        {layers.length === saveGroup.layers.length && layers.length > 0 && <div className="analysis-maps"><label>固定色标指标<select aria-label="分析对照指标" value={metric} onChange={event => setMetric(event.target.value as ComparisonMetric)}><option value="rxDbm">接收功率 (dBm)</option><option value="sinrDb">SINR (dB)</option><option value="rateUpperBoundBps">速率上界 (Mbps)</option></select></label>
          <div className="analysis-maps__grid">{layers.map(layer => <OptimizationMap key={layer.experiment.id} title={`${saveGroup.kind === 'convergence' ? `网格 ${layer.value} m` : `高度 ${layer.value} m`} · ${layer.result.grid.columns}×${layer.result.grid.rows}`} result={layer.result} widthM={layer.project.scene.widthM} heightM={layer.project.scene.heightM} metric={metric} />)}</div>
        </div>}
      </section>}
      {groupList.length > 0 && <details className="analysis-history"><summary>已保存分析组 ({groupList.length})</summary><ul>{groupList.map(item => <li key={item.id}><button type="button" disabled={busy || applying} onClick={() => void selectStoredGroup(item.id)}>{item.kind === 'convergence' ? '网格收敛' : '多高度'} · {item.id} · {item.layerCount} 档 · {item.converged == null ? '无收敛结论' : item.converged ? '达到门限' : '未达到门限'}</button></li>)}</ul></details>}
    </section>

    <section className="analysis-card" aria-labelledby="calibration-title">
      <div className="analysis-card__heading"><div><span className="analysis-eyebrow">仅拟合既有路径损耗指数 n</span><h2 id="calibration-title">实测校准预览</h2></div><button className="analysis-button analysis-button--secondary" type="button" onClick={() => void downloadTemplate()}>下载 CSV 模板</button></div>
      <p className="analysis-lock">只适用于 log-distance 模型；天线、建筑及其他传播参数保持不变。测点高度为绝对 z 坐标。预览和读取记录不会修改工程，现场准确度始终单独标注。</p>
      {project.radioConfig.model !== 'log-distance' && <p className="analysis-inline-error" role="status">当前为自由空间模型，校准入口不可提交。</p>}
      <form className="analysis-form" onSubmit={previewCalibration}>
        <fieldset disabled={busy || applying || hasPendingDraft || project.radioConfig.model !== 'log-distance'}>
          <legend>观测来源与独立验证设置</legend>
          <label>数据来源<select aria-label="数据来源" value={source} onChange={event => setSource(event.target.value as typeof source)}><option value="">请选择来源</option><option value="field">现场观测</option><option value="synthetic">合成软件测试</option></select></label>
          <label>随机种子<input aria-label="校准随机种子" aria-invalid={!parsedCalibrationOptions.ok && parsedCalibrationOptions.field === 0} aria-describedby={!parsedCalibrationOptions.ok && parsedCalibrationOptions.field === 0 ? 'analysis-calibration-error' : undefined} inputMode="numeric" value={seedRaw} onChange={event => setSeedRaw(event.target.value)} /></label>
          <label>验证比例<input aria-label="独立验证比例" aria-invalid={!parsedCalibrationOptions.ok && parsedCalibrationOptions.field === 1} aria-describedby={!parsedCalibrationOptions.ok && parsedCalibrationOptions.field === 1 ? 'analysis-calibration-error' : undefined} type="number" min="0.000001" max="0.5" step="any" value={validationFractionRaw} onChange={event => setValidationFractionRaw(event.target.value)} /></label>
          <div className="analysis-file-row"><label htmlFor="analysis-measurements-file">测量文件 (CSV/JSON)</label><input id="analysis-measurements-file" aria-label="测量文件 CSV 或 JSON" aria-invalid={Boolean(fileError)} aria-describedby={fileError ? 'analysis-file-error' : undefined} type="file" accept=".csv,.json,text/csv,application/json" onChange={event => void onFileChange(event)} /></div>
          {fileName && <p className="analysis-hint">已选文件：{fileName}{fileMeasurements ? `；${fileMeasurements.length.toLocaleString('zh-CN')} 条观测已准备` : ''}</p>}
          {fileError && <p id="analysis-file-error" className="analysis-inline-error" role="alert">{fileError}</p>}
          {!parsedCalibrationOptions.ok && <p id="analysis-calibration-error" className="analysis-inline-error" role="alert">{parsedCalibrationOptions.error}</p>}
        </fieldset>
        <button className="analysis-button analysis-button--primary" type="submit" disabled={busy || applying || hasPendingDraft || project.radioConfig.model !== 'log-distance' || !source || !fileMeasurements?.length || !parsedCalibrationOptions.ok}>预览校准</button>
      </form>
      {calibration && <section className="analysis-result" aria-labelledby="calibration-result-title">
        <div className="analysis-result__heading"><div><h3 id="calibration-result-title">校准记录 {calibration.calibrationId}</h3><p>{new Date(calibration.createdAt).toLocaleString('zh-CN')} · {calibration.synthetic ? '合成软件测试' : '现场观测'} · 现场验证：{calibration.fieldValidation === 'unverified' ? '未验证' : calibration.fieldValidation}</p></div>
          <button className="analysis-button analysis-button--secondary" type="button" onClick={exportCalibration}>导出记录 JSON</button></div>
        <div className="analysis-kpis"><div><span>观测行 / 坐标组</span><strong>{calibration.sampleCounts.rows} / {calibration.sampleCounts.groups}</strong></div><div><span>训练组 / 验证组</span><strong>{calibration.sampleCounts.trainingGroups} / {calibration.sampleCounts.validationGroups}</strong></div><div><span>路径损耗指数 n</span><strong>{compact(calibration.fit.originalExponent)} → {compact(calibration.fit.fittedExponent)}</strong></div><div><span>可辨识性</span><strong>{calibration.fit.distinctDistanceCount >= 3 && calibration.fit.distanceLogSpan >= 0.1 && calibration.fit.designSumSquares > 1e-8 ? '通过' : '条件未满足'}</strong></div><div><span>边界命中</span><strong>{calibration.fit.boundaryHit ? '是' : '否'} [{calibration.fit.minimum}, {calibration.fit.maximum}]</strong></div></div>
        <div className="analysis-table-wrap"><table className="analysis-table"><caption>训练集与独立验证集误差（dB）；留出组不参与拟合。</caption><thead><tr><th scope="col">分组</th><th scope="col">阶段</th><th scope="col">样本行 / 位置组</th><th scope="col">Bias</th><th scope="col">MAE</th><th scope="col">RMSE</th></tr></thead><tbody>
          {(['training', 'validation'] as const).flatMap(partition => (['before', 'after'] as const).map(stage => {
            const stats = calibration.metrics[partition][stage];
            return <tr key={`${partition}-${stage}`}><th scope="row">{partition === 'training' ? '训练集' : '独立验证集'}</th><td>{stage === 'before' ? '校准前' : '校准后'}</td><td>{stats.rowCount} / {stats.groupCount}</td><td>{compact(stats.biasDb)}</td><td>{compact(stats.maeDb)}</td><td>{compact(stats.rmseDb)}</td></tr>;
          }))}
        </tbody></table></div>
        {calibration.limitations.length > 0 && <ul className="analysis-limitations">{calibration.limitations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul>}
        <button className="analysis-button analysis-button--primary" type="button" disabled={!applyGate.allowed || hasPendingDraft || busy || applying} title={applyGate.allowed ? '应用为一次可撤销编辑' : applyGate.reason} onClick={() => void applyCalibration()}>{applying ? '正在应用…' : '应用校准参数'}</button>
        {!applyGate.allowed && <p className="analysis-hint">{applyGate.reason}</p>}
        <p className="analysis-source">应用只替换当前工程的既有路径损耗指数，并通过可撤销编辑事务提交；校准来源 ID：<code>{calibration.calibrationId}</code>。</p>
      </section>}
      {calibrationList.length > 0 && <details className="analysis-history"><summary>已保存校准记录 ({calibrationList.length})</summary><ul>{calibrationList.map(item => <li key={item.calibrationId}><button type="button" disabled={busy || applying} onClick={() => void selectCalibration(item.calibrationId)}>{item.calibrationId} · {new Date(item.createdAt).toLocaleString('zh-CN')} · n={compact(item.fittedExponent)} · {item.synthetic ? '合成测试' : '现场观测'} · {item.fieldValidation ?? '历史记录未提供'}</button></li>)}</ul></details>}
    </section>
  </section>;
}
