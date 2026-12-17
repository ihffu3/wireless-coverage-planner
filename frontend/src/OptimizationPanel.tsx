import { useEffect, useState, type FormEvent } from 'react';
import { OptimizationMap, type ComparisonMetric } from './OptimizationMap';
import { parseOptimizationSettings, selectedCandidateCost } from './optimizationWorkflow';
import type { Experiment, Job, OptimizationRequest, OptimizationResult, Project, SimulationResult } from './types';

const compact = (value: number | null, digits = 2) => value == null || !Number.isFinite(value) ? '—' : value.toLocaleString('zh-CN', { maximumFractionDigits: digits });
const percent = (value: number | null) => value == null ? '无有效点' : `${compact(value * 100)}%`;
const power = (value: number) => `${compact(value)} mW`;

type Props = {
  project: Project;
  baseline: Experiment | null;
  baselineResult: SimulationResult | null;
  baselineCurrent: boolean;
  optimization: Experiment | null;
  result: OptimizationResult | null;
  job: Job | null;
  submitting: boolean;
  error: string;
  canApply: boolean;
  applyDisabledReason: string;
  canRestore: boolean;
  preview: boolean;
  inputBlocked: boolean;
  simulationActive: boolean;
  onStart: (settings: OptimizationRequest) => void;
  onCancel: () => void;
  onApply: () => void;
  onRestore: () => void;
  onPreview: (value: boolean) => void;
};

export function OptimizationPanel(props: Props) {
  const { project, baseline, baselineResult, baselineCurrent, optimization, result, job, submitting, error, canApply, applyDisabledReason, canRestore, preview, inputBlocked, simulationActive, onStart, onCancel, onApply, onRestore, onPreview } = props;
  const [maxStations, setMaxStations] = useState('0');
  const [coverageTarget, setCoverageTarget] = useState('95');
  const [maxEvaluations, setMaxEvaluations] = useState('300');
  const [timeLimitSeconds, setTimeLimitSeconds] = useState('60');
  const [strategy, setStrategy] = useState<'legacy' | 'multistart'>('legacy');
  const [seed, setSeed] = useState('0');
  const [startCount, setStartCount] = useState('4');
  const [metric, setMetric] = useState<ComparisonMetric>('rxDbm');
  const [formError, setFormError] = useState('');
  const [formErrorField, setFormErrorField] = useState<'strategy' | 'seed' | 'startCount' | null>(null);
  useEffect(() => {
    setMaxStations(String(baseline?.inputSnapshot.scene.stations.filter(station => station.enabled).length ?? 0));
    setCoverageTarget('95'); setMaxEvaluations('300'); setTimeLimitSeconds('60'); setStrategy('legacy'); setSeed('0'); setStartCount('4'); setFormError(''); setFormErrorField(null);
  }, [baseline?.id]);
  const active = submitting || job?.status === 'queued' || job?.status === 'running';
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const parsed = parseOptimizationSettings({ baselineId: baseline!.id, maxStations, coverageTarget, maxEvaluations, timeLimitSeconds, strategy, seed, startCount });
    if (!parsed.ok) { setFormError(parsed.error); setFormErrorField(parsed.field ?? null); return; }
    setFormError(''); setFormErrorField(null); onStart(parsed.value);
  };
  const baselineCost = baseline ? selectedCandidateCost(baseline.inputSnapshot, baseline.inputSnapshot.scene.stations) : null;
  const optimizedCost = baseline && result ? selectedCandidateCost(baseline.inputSnapshot, result.stations) : null;
  const candidatesExist = Boolean(baseline?.inputSnapshot.scene.candidates.length);

  return <section className="optimization-workspace" aria-label="基站部署优化">
    <header className="optimization-heading">
      <div><span className="eyebrow">部署优化 · 确定性启发式搜索</span><h1>候选站点优化与方案比较</h1><p>优化使用成功仿真实验的冻结输入；预览不会更改工程，应用后可恢复原站点。</p></div>
      {result && <span className={`result-chip ${preview ? 'preview' : ''}`}>{preview ? '预览方案 · 工程未修改' : '已计算 · 基准快照'}</span>}
    </header>
    <div className="optimization-layout">
      <div className="optimization-main">
        {!baseline || !baselineResult ? <div className="optimization-empty"><strong>需要先完成一次仿真</strong><span>返回“场景”运行成功后，本实验会自动成为优化基准。</span></div> : <>
          <div className={`baseline-banner ${baselineCurrent ? 'ready' : 'stale'}`} role="status">
            <div><strong>{baselineCurrent ? '仿真基准可用' : '当前工程已偏离仿真基准'}</strong><span>{baselineCurrent ? '输入场景、无线参数和候选集均与冻结快照一致。' : '请返回场景，重新运行仿真；旧实验仍作为历史结果保留。'}</span></div>
            <code title="不可变仿真实验 ID">{baseline.id}</code>
          </div>
          <form className="optimization-settings" onSubmit={submit}>
            <label>最大站数 K<input aria-label="最大站数 K" type="number" min="0" max="100" step="1" value={maxStations} disabled={active} onChange={event => setMaxStations(event.target.value)} /></label>
            <label>覆盖目标 (%)<input aria-label="覆盖目标百分比" type="number" min="0" max="100" step="0.1" value={coverageTarget} disabled={active} onChange={event => setCoverageTarget(event.target.value)} /></label>
            <label>评估次数上限<input aria-label="评估次数上限" type="number" min="1" max="100000" step="1" value={maxEvaluations} disabled={active} onChange={event => setMaxEvaluations(event.target.value)} /></label>
            <label>时间上限 (秒)<input aria-label="时间上限秒" type="number" min="0.1" max="3600" step="0.1" value={timeLimitSeconds} disabled={active} onChange={event => setTimeLimitSeconds(event.target.value)} /></label>
            <label>搜索策略<select aria-label="搜索策略" value={strategy} disabled={active} aria-invalid={formErrorField === 'strategy'} aria-describedby={`optimization-strategy-help${formErrorField === 'strategy' ? ' optimization-settings-error' : ''}`} onChange={event => { setStrategy(event.target.value as 'legacy' | 'multistart'); setFormError(''); setFormErrorField(null); }}><option value="legacy">旧版策略 · 单起点（默认）</option><option value="multistart">多起点 · 共享预算</option></select></label>
            <label>随机种子<input aria-label="随机种子" type="number" step="1" min={Number.MIN_SAFE_INTEGER} max={Number.MAX_SAFE_INTEGER} value={seed} disabled={active} aria-invalid={formErrorField === 'seed'} aria-describedby={`optimization-seed-help${formErrorField === 'seed' ? ' optimization-settings-error' : ''}`} onChange={event => { setSeed(event.target.value); setFormError(''); setFormErrorField(null); }} /></label>
            <label>起点数<input aria-label="起点数" type="number" min="1" max="16" step="1" value={startCount} disabled={active || strategy !== 'multistart'} aria-invalid={formErrorField === 'startCount'} aria-describedby={`optimization-start-count-help${formErrorField === 'startCount' ? ' optimization-settings-error' : ''}`} onChange={event => { setStartCount(event.target.value); setFormError(''); setFormErrorField(null); }} /></label>
            <small id="optimization-strategy-help" className="settings-hint">旧版策略保持原有单起点行为；多起点保留旧策略起点，再在共享评估与时间预算内扩展。</small>
            <small id="optimization-seed-help" className="settings-hint">固定整数种子用于复现实验，接受负数；范围为 {Number.MIN_SAFE_INTEGER} 至 {Number.MAX_SAFE_INTEGER}。</small>
            <small id="optimization-start-count-help" className="settings-hint">仅多起点策略可编辑，范围 1–16；预算不足时实际启动数可能少于请求数。</small>
            <div className="fixed-tolerance"><span>比较容差</span><b>1×10⁻⁹</b></div>
            <button className="button primary" type="submit" disabled={!baselineCurrent || active || inputBlocked || simulationActive}>{active ? '正在优化…' : result ? '重新优化' : '开始优化'}</button>
            {active && (!job || job.status === 'queued' || job.status === 'running') && <button className="button secondary" type="button" onClick={onCancel}>取消</button>}
            {(!baselineCurrent || !candidatesExist || simulationActive) && <small className="settings-hint">{simulationActive ? '仿真运行中，请等待新基准完成。' : !baselineCurrent ? '基准过期，不能提交。' : '快照没有候选站点；仍可提交以查看服务端的不可行结果。'}</small>}
            {inputBlocked && <small className="settings-hint">请先修正当前工程的表单错误。</small>}
          </form>
          {(formError || error) && <div id={formError ? 'optimization-settings-error' : undefined} className="error-banner" role="alert">{formError || error}{job?.status === 'failed' && <button onClick={() => document.querySelector<HTMLButtonElement>('.optimization-settings button[type="submit"]')?.click()}>重试</button>}</div>}
          {active && <div className="optimization-job" role="status"><span className="spinner"/><span>{job?.status === 'succeeded' ? '正在读取结果' : job?.stage || '正在排队'} · {Math.round((job?.progress ?? 0) * 100)}%</span><progress max="1" value={job?.progress ?? 0}/></div>}
          {job && !active && <div className={`job-terminal ${job.status}`} role="status">{job.status === 'succeeded' ? `优化完成：${job.stage}` : job.status === 'failed' ? '优化失败，可修正问题后重试。' : job.status === 'cancelled' ? '优化已取消。' : job.status === 'interrupted' ? '服务中断，任务未生成成功实验；可重试。' : ''}</div>}
        </>}
        {result && baseline && baselineResult && <>
          <div className="optimization-result-heading"><div><span className="eyebrow">真实网格对照</span><h2>同一指标 · 同一固定色标</h2></div><label>对比指标<select aria-label="优化对比指标" value={metric} onChange={event => setMetric(event.target.value as ComparisonMetric)}><option value="rxDbm">接收功率 (dBm)</option><option value="sinrDb">SINR (dB)</option><option value="rateUpperBoundBps">速率上界 (Mbps)</option></select></label></div>
          {preview && <div className="preview-notice" role="status"><strong>预览模式 · 未更改工程</strong><span>当前基准有 {baseline.inputSnapshot.scene.stations.length} 个站点，优化方案包含 {result.stations.length} 个站点；方案坐标已列于下方快照中。</span></div>}
          <div className="optimization-maps"><OptimizationMap title="仿真基准" result={baselineResult} widthM={baseline.inputSnapshot.scene.widthM} heightM={baseline.inputSnapshot.scene.heightM} metric={metric}/><OptimizationMap title="优化方案" result={result.result} widthM={baseline.inputSnapshot.scene.widthM} heightM={baseline.inputSnapshot.scene.heightM} metric={metric}/></div>
          <div className="optimization-actions"><button className="button secondary" aria-pressed={preview} onClick={() => onPreview(!preview)}>{preview ? '退出预览' : '预览优化方案'}</button><button className="button primary" onClick={onApply} disabled={!canApply} title={canApply ? '仅替换当前工程的基站列表' : applyDisabledReason}>应用到工程</button><button className="button secondary" onClick={onRestore} disabled={!canRestore}>恢复原站点</button>{!canApply && applyDisabledReason && <span>{applyDisabledReason}</span>}</div>
          <div className="optimization-summary-grid">
            <section className="comparison-card"><h2>优化判定</h2><dl><dt>基准部署约束</dt><dd>{result.baselineFeasible ? '合法' : '不合法'}</dd><dt>方案部署约束</dt><dd>{result.feasible ? '合法' : '不合法'}</dd><dt>可公平比较</dt><dd>{result.fairComparison ? '是' : '否'}</dd><dt>覆盖目标</dt><dd>{result.targetReached ? '已达到' : '未达到'}</dd><dt>目标缺口</dt><dd>{result.targetGap == null ? '无有效覆盖率' : `${compact(result.targetGap * 100)} 个百分点`}</dd><dt>相对改善</dt><dd>{result.improved ? '有改善' : '未找到更优方案'}</dd><dt>停止原因</dt><dd><code>{result.stopReason}</code></dd><dt>真实评估次数</dt><dd>{result.evaluations}</dd></dl>
              <h3>搜索记录</h3><dl><dt>算法版本</dt><dd>{result.algorithmVersion ?? '历史结果未提供'}</dd><dt>策略</dt><dd>{result.strategy ?? '历史结果未提供'}</dd><dt>种子</dt><dd>{result.seed ?? '历史结果未提供'}</dd><dt>请求起点数</dt><dd>{result.requestedStarts ?? '历史结果未提供'}</dd><dt>实际起点数</dt><dd>{result.actualStarts ?? '历史结果未提供'}</dd><dt>评估预算</dt><dd>{result.budget?.maxEvaluations == null ? '历史结果未提供' : `${result.budget.maxEvaluations} 次`}</dd><dt>时间预算</dt><dd>{result.budget?.timeLimitSeconds == null ? '历史结果未提供' : `${compact(result.budget.timeLimitSeconds)} 秒`}</dd><dt title="旧策略基准搜索在共享预算中已消耗的唯一评估数，不是额外预算">旧策略保底已用评估</dt><dd>{result.budget?.legacyEvaluations == null ? '历史结果未提供' : `${result.budget.legacyEvaluations} 次`}</dd></dl>
              {result.comparisonNotes.map(note => <p className="comparison-note" key={note}>{note}</p>)}{result.targetReached ? <p className="outcome-note success">覆盖目标已达到；这不代表全局最优。</p> : <p className="outcome-note">当前启发式搜索未达到覆盖目标；缺口不表示全局不可达。</p>}</section>
            <section className="comparison-card"><h2>实测统计对比</h2><div className="comparison-table-wrap"><table className="comparison-table"><thead><tr><th>指标</th><th>仿真基准</th><th>优化方案</th></tr></thead><tbody>
              <tr><th>覆盖率</th><td>{percent(result.baselineStats.coverageRatio)}</td><td>{percent(result.stats.coverageRatio)}</td></tr>
              <tr><th>SINR P10</th><td>{compact(result.baselineStats.sinrP10Db)} dB</td><td>{compact(result.stats.sinrP10Db)} dB</td></tr>
              <tr><th>总发射功率</th><td>{power(result.baselineStats.totalPowerMw)}</td><td>{power(result.stats.totalPowerMw)}</td></tr>
              <tr><th>启用站数</th><td>{result.baselineStats.stationCount}</td><td>{result.stats.stationCount}</td></tr>
              <tr><th>速率上界 P50</th><td>{compact(result.baselineStats.rateP50Bps == null ? null : result.baselineStats.rateP50Bps / 1e6)} Mbps</td><td>{compact(result.stats.rateP50Bps == null ? null : result.stats.rateP50Bps / 1e6)} Mbps</td></tr>
              <tr><th>候选成本权重</th><td>{baselineCost == null ? '不可比（非候选人工站）' : compact(baselineCost)}</td><td>{optimizedCost == null ? '不可用' : compact(optimizedCost)}</td></tr>
            </tbody></table></div><p className="comparison-note">候选成本是成本权重之和，不代表货币；无法匹配候选 ID 的人工基准不编造成本。不同站数时功率与候选成本不是同站数比较。</p></section>
          </div>
          {result.bestSoFarTrace.length > 0 && <section className="trace-card"><h2>实际评估轨迹 <small>显示最近 {Math.min(20, result.bestSoFarTrace.length)} 条真实 best-so-far 记录</small></h2><div className="comparison-table-wrap"><table className="comparison-table trace-table"><thead><tr><th>评估</th><th>阶段</th><th>覆盖率</th><th>SINR P10</th><th>总功率</th><th>成本权重</th><th>站点 ID</th></tr></thead><tbody>{result.bestSoFarTrace.slice(-20).map(item => <tr key={`${item.evaluation}-${item.stage}`}><td>{item.evaluation}</td><td>{item.stage}</td><td>{percent(item.coverageRatio)}</td><td>{compact(item.sinrP10Db)} dB</td><td>{power(item.totalPowerMw)}</td><td>{compact(item.cost)}</td><td>{item.stationIds.join('、') || '—'}</td></tr>)}</tbody></table></div></section>}
          <details className="optimization-input-summary"><summary>优化输入快照与站点方案</summary><p>模型 {baseline.modelVersion} · 软件 {baseline.softwareVersion} · 网格 {baselineResult.grid.stepM} m · 频率 {compact(baseline.inputSnapshot.radioConfig.frequencyHz / 1e9, 3)} GHz · 实验 {baseline.id}</p><ul>{result.stations.map(station => <li key={station.id}>{station.name}（{station.id}）：东 {compact(station.x)} m，北 {compact(station.y)} m，高 {compact(station.z)} m，{compact(station.txPowerDbm)} dBm</li>)}</ul></details>
          {optimization && <small className="experiment-meta">优化实验 {optimization.id} · {new Date(optimization.createdAt).toLocaleString('zh-CN')} · 输入 {optimization.inputHash.slice(0, 12)}…</small>}
        </>}
      </div>
      <aside className="optimization-side"><h2>优化基准概览</h2>{baseline && baselineResult ? <><dl><dt>基准实验</dt><dd><code>{baseline.id}</code></dd><dt>项目</dt><dd>{baseline.inputSnapshot.name}</dd><dt>启用基准站</dt><dd>{baseline.inputSnapshot.scene.stations.filter(station => station.enabled).length}</dd><dt>候选点</dt><dd>{baseline.inputSnapshot.scene.candidates.length}</dd><dt>无线模型</dt><dd>{baseline.inputSnapshot.radioConfig.model === 'free-space' ? '自由空间' : '对数距离'}</dd><dt>基准覆盖率</dt><dd>{percent(baselineResult.stats.coverageRatio)}</dd><dt>基准 SINR P10</dt><dd>{compact(baselineResult.stats.sinrP10Db)} dB</dd></dl><p>模型、网格、门限及候选集均固定于该次仿真实验。优化结果不会覆盖该快照。</p></> : <p>完成一次成功仿真后，冻结的工程输入和计算网格会显示在这里。</p>}
        <div className="side-separator"/><h3>优化操作</h3><ol><li>确认当前输入与仿真基准一致。</li><li>设置最大站数、覆盖目标和计算预算。</li><li>查看真实结果与评估轨迹。</li><li>预览后再明确应用；保存仍由顶部“保存”完成。</li></ol><small>固定比较容差 1×10⁻⁹。覆盖目标未达不等于部署约束非法。</small></aside>
    </div>
  </section>;
}
