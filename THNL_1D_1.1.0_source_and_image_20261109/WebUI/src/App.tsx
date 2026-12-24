import { Component, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties, PointerEvent as ReactPointerEvent, ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  Badge,
  Button,
  Empty,
  Input,
  InputNumber,
  Message,
  Modal,
  Progress as ArcoProgress,
  Spin,
  Select,
  Tabs,
  Tag,
  Tooltip,
} from '@arco-design/web-react';
import {
  IconApps,
  IconCamera,
  IconCheckCircle,
  IconClockCircle,
  IconCloseCircle,
  IconCode,
  IconCopy,
  IconDelete,
  IconEdit,
  IconFile,
  IconFolder,
  IconPause,
  IconPlayArrow,
  IconPlus,
  IconRefresh,
  IconRobot,
  IconSearch,
  IconSend,
  IconSettings,
  IconThunderbolt,
} from '@arco-design/web-react/icon';
import { ThnlApi } from './api';
import type { Attachment, ChatMessage, ChatSummary, FileContent, Health, KnowledgeDocument, KnowledgeSource, ModelSettings, Phase2Health, Phase2Job, Phase2Step, Progress, RetrievalMode, RunData, TabularResponse, Task, TaskStatus, ThermalSummary, WorkspaceFile } from './types';

const { TextArea } = Input;
const TabPane = Tabs.TabPane;
const TERMINAL = new Set(['completed', 'failed', 'stopped']);
const DEFAULT_API_URL = 'http://127.0.0.1:8090';
const DEFAULT_MODEL_SETTINGS: ModelSettings = { model_type: '云端模型', vendor: '自定义', model: '', base_url: '', temperature: 0.7, api_key_configured: false };
const LAST_OPEN_KEY = 'thnl-last-open';
const DEFAULT_PROMPT = `请完成高压涡轮一级方案设计与参数优化。

已知条件：涡轮膨胀比 1.8，进口总压 1080KPa，总温 1913.64K，进口流量 1080.28kg/s。

请从一维设计参数中智能选择 10 个参数进行推荐，优先包括反力度、速度比、ALF1、Rm1/Rm2、载荷系数、导叶弦长和动叶弦长，并补充三个合理参数。满足：叶片高度不低于 10mm，AN² 不超过 37×10⁶，导叶出口马赫数不大于 1.5。`;

const SUGGESTIONS = [
  { label: '高压涡轮一级方案优化', prompt: DEFAULT_PROMPT },
  {
    label: '基于现有工况寻找可行参数',
    prompt: `${DEFAULT_PROMPT}\n\n优先寻找满足全部约束的可行参数组合，并说明不可行项。`,
  },
  {
    label: '比较多组叶片设计方案',
    prompt: `${DEFAULT_PROMPT}\n\n请生成并比较多组候选方案，重点分析可行性和关键指标差异。`,
  },
];

function rememberLastOpen(value: string | null) {
  try {
    if (value) localStorage.setItem(LAST_OPEN_KEY, value);
    else localStorage.removeItem(LAST_OPEN_KEY);
  } catch {
    // Ignore storage failures; restore is best-effort.
  }
}

function readLastOpen() {
  try {
    return localStorage.getItem(LAST_OPEN_KEY);
  } catch {
    return null;
  }
}

async function copyMessage(content: string) {
  try {
    await navigator.clipboard.writeText(content);
  } catch {
    const textarea = document.createElement('textarea');
    textarea.value = content;
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    document.execCommand('copy');
    textarea.remove();
  }
  Message.success('已复制');
}

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || '').split(',', 2)[1] || '');
    reader.onerror = () => reject(reader.error || new Error('文件读取失败'));
    reader.readAsDataURL(file);
  });
}

const STATUS_META: Record<string, { label: string; color: string }> = {
  created: { label: '已创建', color: 'gray' },
  running: { label: '运行中', color: 'arcoblue' },
  completed: { label: '已完成', color: 'green' },
  failed: { label: '失败', color: 'red' },
  stopped: { label: '已停止', color: 'orange' },
};

const PHASES = [
  ['task_parse', '任务理解', '解析设计目标与约束'],
  ['initialize', '方案生成', '生成首批候选参数'],
  ['surrogate', '模型更新', '更新工程判断与代理模型'],
  ['acquire', '参数推荐', '推荐下一批候选方案'],
  ['evaluate', '软件评估', '调用一维设计软件计算'],
  ['stop', '收敛判断', '检查目标与停止条件'],
] as const;

function formatTime(value?: string | null) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}

function compactRunName(runId: string) {
  const parts = runId.split('_');
  return parts.length > 2 ? `${parts.slice(2).join('_')} · ${parts[1]}` : runId;
}

function latestRunId(messages: ChatMessage[]) {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const runId = messages[index].run_id;
    if (runId) return runId;
  }
  return null;
}

function statusMeta(status?: TaskStatus) {
  return STATUS_META[status ?? ''] ?? { label: status || '未知', color: 'gray' };
}

function valueText(value: unknown) {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

const PARAMETER_META: Record<string, { label: string; symbol: string; unit: string }> = {
  stage_count: { label: '涡轮级数', symbol: 'Z', unit: '级' },
  p4_kpa: { label: '进口总压', symbol: 'P₄*', unit: 'kPa' },
  t4_k: { label: '进口总温', symbol: 'T₄*', unit: 'K' },
  mass_flow_kg_s: { label: '进口流量', symbol: 'G', unit: 'kg/s' },
  pi_turbine: { label: '涡轮膨胀比', symbol: 'πT', unit: '—' },
  pi_stage: { label: '级压比', symbol: 'πstage', unit: '—' },
  w_stage: { label: '反力度', symbol: 'W', unit: '—' },
  miu_stage: { label: '速度比', symbol: 'μ', unit: '—' },
  alf1_stage_deg: { label: '导叶出口气流角', symbol: 'α₁', unit: '°' },
  rm_stage: { label: '半径比', symbol: 'Rm₁/Rm₂', unit: '—' },
  lu_stage: { label: '载荷系数', symbol: 'Lu', unit: '—' },
  chord_s_mm: { label: '导叶弦长', symbol: 'Cs', unit: 'mm' },
  chord_r_mm: { label: '动叶弦长', symbol: 'Cr', unit: 'mm' },
  n_rotating_rpm: { label: '转速', symbol: 'N', unit: 'rpm' },
  eff_stage: { label: '级效率', symbol: 'ηstage', unit: '—' },
  loss_sr: { label: '导叶动叶损失比', symbol: 'LossS/R', unit: '—' },
};

function parameterKey(path: string) {
  return path.split('.').pop()?.replace(/\[\d+\]/g, '') || path;
}

function parameterMeta(path: string, rawName?: unknown) {
  const key = parameterKey(path);
  return PARAMETER_META[key] ?? { label: String(rawName || key), symbol: key, unit: '—' };
}

function flattenFixedInput(value: unknown, path = ''): Array<{ path: string; value: unknown }> {
  if (Array.isArray(value)) {
    return value.flatMap((item, index) => flattenFixedInput(item, `${path}[${index + 1}]`));
  }
  if (value && typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>).flatMap(([key, item]) => {
      const next = path ? `${path}.${key}` : key;
      return flattenFixedInput(item, next);
    });
  }
  return [{ path, value }];
}

function recommendedInputValue(result: RunData['result'] | undefined, parameterName: string) {
  const values = result?.recommended_solution?.values ?? {};
  const normalized = parameterName.replace(/^input\./, '');
  const match = Object.entries(values).find(([key]) => key.replace(/^input\./, '') === normalized || key.endsWith(normalized));
  return match?.[1];
}

function splitReason(reason?: string) {
  if (!reason) return [];
  return reason.split(/(?:[。；;]\s*|\n+)/).map((item) => item.trim()).filter(Boolean);
}

function objectiveRuleText(rule: unknown) {
  if (!rule || typeof rule !== 'object') return valueText(rule);
  const item = rule as Record<string, unknown>;
  const metric = Array.isArray(item.metric) ? item.metric.join('、') : valueText(item.metric);
  const limits = [
    item.lower !== null && item.lower !== undefined ? `≥ ${valueText(item.lower)}` : '',
    item.upper !== null && item.upper !== undefined ? `≤ ${valueText(item.upper)}` : '',
  ].filter(Boolean).join('，');
  const unit = item.unit ? ` ${valueText(item.unit)}` : '';
  return `${valueText(item.metric_raw_name || metric)}（${metric}）：${limits || '按规则判定'}${unit}`;
}

function stopReasonText(reason?: string) {
  if (!reason) return '优化任务达到停止条件';
  if (/max_feasible_results/i.test(reason)) return '达到可行方案停止阈值（按完整批次评估，最终数量可能超过阈值）';
  if (/max_rounds/i.test(reason)) return '达到最大优化轮次';
  return reason;
}

function constraintStatusText(status?: string) {
  if (status === 'passed') return '通过';
  if (status === 'failed') return '未通过';
  return '未评估';
}

const OUTPUT_METRIC_META: Record<string, { label: string; unit: string }> = {
  Height_1: { label: '导叶叶片高度', unit: 'mm' },
  Height_2: { label: '动叶叶片高度', unit: 'mm' },
  AN2: { label: 'AN²', unit: '×10⁶' },
  Ma1: { label: '导叶出口马赫数', unit: '—' },
  Ma2: { label: '动叶出口马赫数', unit: '—' },
  Pi_Stage: { label: '级压比', unit: '—' },
  Power: { label: '功率', unit: 'kW' },
};

function outputMetricMeta(path: string) {
  const key = parameterKey(path);
  return OUTPUT_METRIC_META[key] ?? { label: key, unit: '—' };
}

function executionStateText(value?: string) {
  if (!value) return '未开始';
  const meta = STATUS_META[value];
  if (meta) return meta.label;
  const phase = PHASES.find(([key]) => key === value);
  return phase?.[1] || value;
}

function RecommendedSolution({ data }: { data?: RunData['result'] }) {
  if (!data?.ready) return null;
  if (data.constraint_validation && !data.constraint_validation.passed) {
    return <div className="recommendation-card empty"><h3>最终推荐方案</h3><p>{data.constraint_validation.message}</p><p>现有计算结果仅作为过程数据保留，修正约束映射并重新评估前不生成最终推荐方案。</p></div>;
  }
  const solution = data.recommended_solution;
  if (!solution) {
    return <div className="recommendation-card empty"><h3>最终推荐方案</h3><p>Evaluator 未产生可行方案，暂无可推荐结果。</p></div>;
  }
  const inputs = Object.entries(solution.values ?? {}).filter(([key]) => key.startsWith('input.'));
  const outputs = Object.entries(solution.values ?? {}).filter(([key]) => key.startsWith('output.'));
  return (
    <div className="recommendation-card">
      <div className="recommendation-heading"><div><span>最终推荐方案</span><strong>{solution.recommendation_id || solution.candidate_id}</strong></div><Tag color="green">Evaluator 可行</Tag></div>
      <p className="recommendation-identifiers">候选方案 ID：{solution.candidate_id} · Evaluation ID：{solution.evaluation_id || '—'}</p>
      <p className="ranking-rule">推荐依据：{data.ranking_rule}</p>
      <h4>输入参数</h4>
      <dl>{inputs.map(([key, value]) => { const path = key.replace(/^input\./, ''); const meta = parameterMeta(path); return <div key={key}><dt title={path}>{meta.label}</dt><dd>{valueText(value)}{meta.unit !== '—' ? ` ${meta.unit}` : ''}</dd></div>; })}</dl>
      <h4>关键输出指标</h4>
      <dl>{outputs.map(([key, value]) => { const path = key.replace(/^output\./, ''); const meta = outputMetricMeta(path); return <div key={key}><dt title={path}>{meta.label}</dt><dd>{valueText(value)}{meta.unit !== '—' ? ` ${meta.unit}` : ''}</dd></div>; })}</dl>
      <h4>约束校验</h4>
      <div className="constraint-list">{(solution.constraints ?? []).map((constraint, index) => (
        <div className={`constraint-row ${constraint.status}`} key={`${constraint.metric}-${index}`}>
          <div><strong>{constraint.name || constraint.metric}</strong><span>{constraint.threshold} {constraint.unit || ''}</span></div>
          <div><strong>{constraint.actual ?? '—'} {constraint.unit || ''}</strong><Tag color={constraint.status === 'passed' ? 'green' : constraint.status === 'failed' ? 'red' : 'gray'}>{constraintStatusText(constraint.status)}</Tag></div>
        </div>
      ))}</div>
    </div>
  );
}

function CompletedRunSummary({ data, counts }: { data?: RunData['result']; counts: NonNullable<Progress['counts']> }) {
  const solution = data?.recommended_solution;
  const feasibleCount = data?.result?.summary?.feasible_count ?? counts.feasible_result_count ?? 0;
  const evaluatedCount = data?.result?.summary?.observation_count ?? counts.evaluation_point_count ?? counts.result_row_count ?? 0;

  if (!data?.ready) {
    return <div className="completed-run-summary"><strong>任务已完成</strong><p>结果正在汇总，完整结果可直接在下方展开查看。</p></div>;
  }

  if (data.constraint_validation && !data.constraint_validation.passed) {
    return (
      <div className="completed-run-summary warning">
        <strong>优化计算已完成，但结果未通过完整约束验收</strong>
        <p>{data.constraint_validation.message} 本次 {feasibleCount} 条旧口径可行记录仅作为过程数据保留，不能视为满足用户全部约束的最终方案。</p>
      </div>
    );
  }

  if (!solution) {
    return (
      <div className="completed-run-summary warning">
        <strong>任务已完成，暂未得到可推荐方案</strong>
        <p>本次累计评估 {evaluatedCount} 个点，未找到满足全部约束的可行方案。详细评估结果和失败原因可在下方完整结果中查看。</p>
      </div>
    );
  }

  const constraints = solution.constraints ?? [];
  const passedCount = constraints.filter((item) => item.status === 'passed').length;
  const failedCount = constraints.filter((item) => item.status === 'failed').length;
  const pendingCount = constraints.length - passedCount - failedCount;
  const preferredMetrics = ['Height_1', 'Height_2', 'AN2', 'Ma1', 'Ma2', 'Pi_Stage', 'Power'];
  const outputs = Object.entries(solution.values ?? {})
    .filter(([key]) => key.startsWith('output.'))
    .sort(([left], [right]) => {
      const leftIndex = preferredMetrics.indexOf(parameterKey(left));
      const rightIndex = preferredMetrics.indexOf(parameterKey(right));
      return (leftIndex < 0 ? preferredMetrics.length : leftIndex) - (rightIndex < 0 ? preferredMetrics.length : rightIndex);
    })
    .slice(0, 4);

  return (
    <div className="completed-run-summary">
      <strong>优化已完成，已找到 {Math.max(1, feasibleCount)} 个可行方案</strong>
      <p>
        推荐方案：{solution.recommendation_id || solution.candidate_id || '最优可行方案'}。
        {constraints.length > 0 && (failedCount > 0
          ? `约束校验 ${passedCount} 项通过、${failedCount} 项未通过${pendingCount > 0 ? `、${pendingCount} 项未评估` : ''}。`
          : pendingCount > 0 ? `约束校验 ${passedCount} 项通过、${pendingCount} 项未评估。` : `已通过全部 ${passedCount} 项约束校验。`)}
      </p>
      {outputs.length > 0 && <div className="completed-run-metrics">{outputs.map(([key, value]) => {
        const meta = outputMetricMeta(key);
        return <span key={key}><small>{meta.label}</small><b>{valueText(value)}{meta.unit !== '—' ? ` ${meta.unit}` : ''}</b></span>;
      })}</div>}
      <p className="completed-run-file-note">完整参数、全部候选方案和迭代记录可在下方完整结果中展开查看。</p>
    </div>
  );
}

function ToolTimeline({ progress }: { progress?: Progress }) {
  const phase = progress?.phase;
  let active = PHASES.findIndex(([key]) => key === phase);
  if (phase === 'starting') active = -1;
  if (phase === 'completed') active = PHASES.length;

  return (
    <div className="tool-timeline">
      {PHASES.map(([key, title, description], index) => {
        const completed = index < active || phase === 'completed';
        const current = index === active;
        return (
          <div className={`timeline-row ${completed ? 'completed' : ''} ${current ? 'current' : ''}`} key={key}>
            <div className="timeline-marker">
              {completed ? <IconCheckCircle /> : current ? <span className="pulse-dot" /> : <span className="empty-dot" />}
            </div>
            <div className="timeline-copy">
              <strong>{title}</strong>
              <span>{current && progress?.round_index != null ? `第 ${progress.round_index} 轮 · ` : ''}{description}</span>
            </div>
            {current && <Tag size="small" color="arcoblue">进行中</Tag>}
          </div>
        );
      })}
    </div>
  );
}

function DataGrid({ data, variant }: { data?: TabularResponse; variant: 'candidate' | 'evaluation' }) {
  const rows = data?.rows ?? [];
  if (!rows.length) return <Empty description="尚无数据" />;
  const preferred = variant === 'evaluation'
    ? ['point_index', 'passed', 'message', 'validation_failed_fields']
    : ['point_index', ...((data?.columns ?? []).filter((key) => key !== 'point_index'))];
  const specialColumns = variant === 'evaluation' ? ['evaluation_id'] : [];
  const columns = ['round_index', 'candidate_id', ...specialColumns, ...preferred.filter((key) => (data?.columns ?? []).includes(key))];
  const uniqueColumns = [...new Set(columns)].slice(0, 8);

  return (
    <div className="data-grid-wrap">
      <table className="data-grid">
        <thead><tr>{uniqueColumns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
        <tbody>
          {rows.slice(0, 100).map((row, index) => (
            <tr key={`${row.candidate_id ?? 'row'}-${index}`}>
              {uniqueColumns.map((column) => (
                <td key={column}>{valueText(column === 'round_index' ? row.round_index : column === 'candidate_id' ? row.candidate_id : column === 'evaluation_id' ? row.evaluation_id : row.values?.[column])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type EvaluationState = 'feasible' | 'constraint_failed' | 'calculation_failed';

function evaluationState(row: TabularResponse['rows'][number]): EvaluationState {
  const message = String(row.values?.message ?? '').toLowerCase();
  if (message.includes('error:') || message.includes('failed to calculate') || message.includes('计算失败')) return 'calculation_failed';
  return String(row.values?.passed ?? '').toLowerCase() === 'true' ? 'feasible' : 'constraint_failed';
}

function metricValue(row: TabularResponse['rows'][number], metric: string) {
  const entry = Object.entries(row.values ?? {}).find(([key]) => key === metric || key.endsWith(`.${metric}`));
  return entry?.[1];
}

function statusLabel(state: EvaluationState) {
  if (state === 'feasible') return '可行';
  if (state === 'constraint_failed') return '约束未通过';
  return '计算失败';
}

function EvaluationPanel({ data, rules }: { data?: TabularResponse; rules?: unknown[] }) {
  const PAGE_SIZE = 20;
  const rows = data?.rows ?? [];
  const [stateFilter, setStateFilter] = useState('all');
  const [roundFilter, setRoundFilter] = useState('all');
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<TabularResponse['rows'][number] | null>(null);
  const rounds = [...new Set(rows.map((row) => row.round_index ?? 0))].sort((a, b) => a - b);
  const filtered = rows.filter((row) => (stateFilter === 'all' || evaluationState(row) === stateFilter)
    && (roundFilter === 'all' || String(row.round_index ?? 0) === roundFilter));
  const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const pageRows = filtered.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);
  const summaries = rounds.map((round) => {
    const current = rows.filter((row) => (row.round_index ?? 0) === round);
    const feasible = current.filter((row) => evaluationState(row) === 'feasible').length;
    const successful = current.filter((row) => evaluationState(row) !== 'calculation_failed').length;
    const previous = rows.filter((row) => (row.round_index ?? 0) === round - 1);
    const previousFeasible = previous.filter((row) => evaluationState(row) === 'feasible').length;
    return { round, total: current.length, successful, feasible, feasibleRate: successful ? (feasible / successful) * 100 : 0, delta: round === rounds[0] ? null : feasible - previousFeasible };
  });

  if (!rows.length) return <Empty description="尚无评估数据" />;
  return (
    <div className="panel-scroll evaluation-panel">
      <div className="round-summary-grid">
        {summaries.map((summary) => (
          <div className="round-summary" key={summary.round}>
            <strong>第 {summary.round} 轮</strong>
            <span>评估 {summary.total} · 成功 {summary.successful}</span>
            <span>可行 {summary.feasible} · 成功结果可行率 {summary.feasibleRate.toFixed(1)}%{summary.delta === null ? '' : ` · 较上轮 ${summary.delta >= 0 ? '+' : ''}${summary.delta}`}</span>
          </div>
        ))}
      </div>
      <div className="evaluation-filters">
        <label>状态<select value={stateFilter} onChange={(event) => { setStateFilter(event.target.value); setPage(1); }}><option value="all">全部</option><option value="feasible">可行</option><option value="constraint_failed">约束未通过</option><option value="calculation_failed">计算失败</option></select></label>
        <label>轮次<select value={roundFilter} onChange={(event) => { setRoundFilter(event.target.value); setPage(1); }}><option value="all">全部轮次</option>{rounds.map((round) => <option value={round} key={round}>第 {round} 轮</option>)}</select></label>
      </div>
      <div className="data-grid-wrap readable-grid">
        <table className="data-grid"><thead><tr><th>轮次</th><th>候选批次</th><th>评估点</th><th>计算状态</th><th>约束判定</th><th>AN²（×10⁶）</th><th>导叶出口 Ma1</th></tr></thead>
          <tbody>{pageRows.map((row, index) => {
            const state = evaluationState(row);
            return <tr className="clickable-row" key={`${row.candidate_id}-${row.result_index}-${index}`} onClick={() => setSelected(row)}>
              <td>第 {row.round_index ?? 0} 轮</td><td title={row.candidate_id || ''}>{row.candidate_id ? `…${row.candidate_id.slice(-8)}` : '—'}</td><td>{valueText(row.values?.point_index ?? row.result_index)}</td><td>{state === 'calculation_failed' ? '失败' : '成功'}</td><td><span className={`status-pill ${state}`}>{statusLabel(state)}</span></td><td>{valueText(metricValue(row, 'AN2'))}</td><td>{valueText(metricValue(row, 'Ma1'))}</td>
            </tr>;
          })}</tbody>
        </table>
      </div>
      <div className="evaluation-pagination"><span>共 {filtered.length} 个评估点</span><div><Button size="mini" disabled={currentPage <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))}>上一页</Button><span>{currentPage} / {pageCount}</span><Button size="mini" disabled={currentPage >= pageCount} onClick={() => setPage((value) => Math.min(pageCount, value + 1))}>下一页</Button></div></div>
      {selected && <div className="candidate-detail"><div className="candidate-detail-heading"><h3>候选方案详情</h3><Button size="mini" onClick={() => setSelected(null)}>关闭</Button></div><dl>
        <div><dt>Candidate ID</dt><dd>{selected.candidate_id || '—'}</dd></div><div><dt>Evaluation ID</dt><dd>{selected.evaluation_id || '—'}</dd></div><div><dt>评估点</dt><dd>{valueText(selected.values?.point_index)}</dd></div><div><dt>结果</dt><dd>{statusLabel(evaluationState(selected))}</dd></div>
      </dl>{constraintFailureDetails(selected, rules).length > 0 && <div className="constraint-failure-detail"><strong>未通过或未评估的约束</strong><ul>{constraintFailureDetails(selected, rules).map((detail) => <li key={detail}>{detail}</li>)}</ul></div>}<details><summary>完整原始数据</summary><pre className="preview-pre">{JSON.stringify(selected.values, null, 2)}</pre></details></div>}
      <details className="advanced-details"><summary>高级详情：原始评估表</summary><DataGrid data={data} variant="evaluation" /></details>
    </div>
  );
}

type ChartSeries = { name: string; values: Array<{ value: number | null; row: TabularResponse['rows'][number] }> };

const VISUAL_METRICS = [
  { key: 'Height_1', label: '导叶叶片高度', unit: 'mm' }, { key: 'Height_2', label: '动叶叶片高度', unit: 'mm' },
  { key: 'AN2', label: 'AN²', unit: '×10⁶' }, { key: 'Pi_Stage', label: '级压比 Pi_Stage', unit: '—' },
  { key: 'Power', label: '功率 Power', unit: 'kW' }, { key: 'Ma1', label: '导叶出口 Ma1', unit: '—' },
  { key: 'Ma2', label: '动叶出口 Ma2', unit: '—' }, { key: 'Coef_Mass', label: '流量系数', unit: '—' },
] as const;

function numericValue(value: unknown) {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value === 'string' && value.trim() !== '') { const parsed = Number(value); return Number.isFinite(parsed) ? parsed : null; }
  return null;
}

function outputStages(data?: TabularResponse) {
  return [...new Set((data?.columns ?? []).map((column) => column.match(/^output\.stages\[(\d+)\]\./)?.[1]).filter(Boolean).map(Number))].sort((a, b) => a - b);
}

function metricSeries(data: TabularResponse | undefined, metricKey: string): ChartSeries[] {
  return outputStages(data).map((stage) => {
    const column = `output.stages[${stage}].${metricKey}`;
    if (!data?.columns.includes(column)) return null;
    return { name: `第 ${stage} 级`, values: data.rows.map((row) => ({ value: numericValue(row.values?.[column]), row })) };
  }).filter((series): series is ChartSeries => series !== null && series.values.some((point) => point.value !== null));
}

function availableVisualMetrics(data?: TabularResponse) {
  const outputKeys = [...new Set((data?.columns ?? []).map((column) => column.match(/^output\.stages\[\d+\]\.(.+)$/)?.[1]).filter((key): key is string => Boolean(key)))];
  return outputKeys
    .filter((key) => metricSeries(data, key).length > 0)
    .map((key) => {
      const known = VISUAL_METRICS.find((item) => item.key === key);
      if (known) return known;
      const meta = outputMetricMeta(key);
      return { key, label: meta.label, unit: meta.unit };
    })
    .sort((left, right) => {
      const leftIndex = VISUAL_METRICS.findIndex((item) => item.key === left.key);
      const rightIndex = VISUAL_METRICS.findIndex((item) => item.key === right.key);
      return (leftIndex < 0 ? VISUAL_METRICS.length : leftIndex) - (rightIndex < 0 ? VISUAL_METRICS.length : rightIndex);
    });
}

function constraintFailureDetails(row: TabularResponse['rows'][number], rules?: unknown[]) {
  return (rules ?? []).flatMap((item) => {
    if (!item || typeof item !== 'object') return [];
    const rule = item as Record<string, unknown>;
    const metric = String(rule.metric || '');
    const actual = numericValue(metricValue(row, metric));
    const lower = numericValue(rule.lower);
    const upper = numericValue(rule.upper);
    const failed = actual === null || (lower !== null && actual < lower) || (upper !== null && actual > upper);
    if (!failed) return [];
    const threshold = lower !== null && upper !== null ? `${lower}～${upper}` : lower !== null ? `≥ ${lower}` : upper !== null ? `≤ ${upper}` : '按规则判定';
    return [`${String(rule.metric_raw_name || metric)}：${actual === null ? '未评估' : actual}（要求 ${threshold}${rule.unit ? ` ${String(rule.unit)}` : ''}）`];
  });
}

function LineChart({ title, unit, series, threshold, rules }: { title: string; unit: string; series: ChartSeries[]; threshold?: number | null; rules?: unknown[] }) {
  const values = series.flatMap((item) => item.values.map((point) => point.value).filter((value): value is number => value !== null));
  if (!values.length) return <Empty description="暂无可绘制数据：工具未输出该指标" />;
  const width = 560; const height = 220; const left = 48; const right = 16; const top = 27; const bottom = 34;
  const plotWidth = width - left - right; const plotHeight = height - top - bottom;
  const pointCount = Math.max(...series.map((item) => item.values.length), 1);
  let min = Math.min(...values, ...(threshold == null ? [] : [threshold])); let max = Math.max(...values, ...(threshold == null ? [] : [threshold]));
  if (min === max) { min -= 1; max += 1; }
  const span = max - min; const x = (index: number) => left + (pointCount <= 1 ? plotWidth / 2 : (index / (pointCount - 1)) * plotWidth); const y = (value: number) => top + (1 - (value - min) / span) * plotHeight;
  const grid = [0, .25, .5, .75, 1].map((ratio) => min + span * ratio).map((label) => ({ label, lineY: y(label) }));
  const pathFor = (item: ChartSeries) => { let path = ''; let started = false; item.values.forEach((point, index) => { if (point.value === null) { started = false; return; } const part = `${x(index).toFixed(2)} ${y(point.value).toFixed(2)}`; path += started ? ` L ${part}` : ` M ${part}`; started = true; }); return path; };
  const points = series.flatMap((item) => item.values.map((point, index) => point.value === null ? null : { ...point, index, series: item.name }).filter((point): point is { value: number; row: TabularResponse['rows'][number]; index: number; series: string } => point !== null));
  return <div className="viz-chart"><div className="viz-chart-title">{title}</div><svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={title}>
    {grid.map((item) => <g key={item.lineY}><line x1={left} x2={width - right} y1={item.lineY} y2={item.lineY} stroke="#e8ecf2" /><text x={left - 7} y={item.lineY + 3} textAnchor="end" fontSize="10" fill="#9aa2b1">{Number.isInteger(item.label) ? item.label : item.label.toFixed(2)}</text></g>)}
    <line x1={left} x2={left} y1={top} y2={height - bottom} stroke="#dfe4ed" /><line x1={left} x2={width - right} y1={height - bottom} y2={height - bottom} stroke="#dfe4ed" />
    <text x={left} y={13} fontSize="9" fill="#7b8598">{unit}</text><text x={(left + width - right) / 2} y={height - 7} textAnchor="middle" fontSize="9" fill="#7b8598">评估点</text>
    {threshold != null && <g><line x1={left} x2={width - right} y1={y(threshold)} y2={y(threshold)} stroke="#d44d53" strokeDasharray="5 4" /><text x={width - right - 3} y={y(threshold) - 4} textAnchor="end" fontSize="9" fill="#bd3f45">阈值 {threshold}</text></g>}
    {series.map((item) => <path key={item.name} d={pathFor(item)} fill="none" stroke="#9cabc5" strokeWidth="1.5" />)}
    {points.map((point, index) => { const state = evaluationState(point.row); const color = state === 'feasible' ? '#24a06b' : state === 'constraint_failed' ? '#e19a32' : '#d44d53'; const failures = constraintFailureDetails(point.row, rules); return <circle className="viz-point" key={index} cx={x(point.index)} cy={y(point.value)} r="3" fill={color}><title>{`${point.series} · 第 ${point.row.round_index ?? 0} 轮 · ${point.row.candidate_id || '—'} · ${point.value} ${unit} · ${statusLabel(state)}${failures.length ? `\n${failures.join('\n')}` : ''}`}</title></circle>; })}
  </svg><div className="viz-legend"><span><i style={{ background: '#24a06b' }} />可行点</span><span><i style={{ background: '#e19a32' }} />约束失败点</span><span><i style={{ background: '#d44d53' }} />计算失败点</span></div></div>;
}

function LatestMetricValues({ data, metricKey, unit }: { data?: TabularResponse; metricKey: string; unit: string }) {
  const rows = data?.rows ?? [];
  const latest = outputStages(data).map((stage) => { const column = `output.stages[${stage}].${metricKey}`; let value: number | null = null; let candidateId = ''; for (let index = rows.length - 1; index >= 0; index -= 1) { const parsed = numericValue(rows[index].values?.[column]); if (parsed !== null) { value = parsed; candidateId = rows[index].candidate_id || ''; break; } } return { stage, value, candidateId }; });
  if (!latest.length) return <p>工具未输出该指标。</p>;
  return <dl>{latest.map((item) => <div key={item.stage}><dt>第 {item.stage} 级</dt><dd>{item.value === null ? '工具未输出' : `${item.value} ${unit}${item.candidateId ? ` · ${item.candidateId}` : ''}`}</dd></div>)}</dl>;
}

function RecommendedMetricValues({ result, metricKey, unit }: { result?: RunData['result']; metricKey: string; unit: string }) {
  if (result?.constraint_validation && !result.constraint_validation.passed) return <p>约束映射不完整，暂不生成最优可行值。</p>;
  const values = result?.recommended_solution?.values ?? {};
  const matches = Object.entries(values).filter(([key]) => key.startsWith('output.') && parameterKey(key) === metricKey);
  if (!matches.length) return <p>最终推荐方案未输出该指标。</p>;
  return <dl>{matches.map(([key, value]) => <div key={key}><dt>{key.match(/stages\[(\d+)\]/)?.[1] ? `第 ${key.match(/stages\[(\d+)\]/)?.[1]} 级` : '推荐方案'}</dt><dd>{valueText(value)} {unit}</dd></div>)}</dl>;
}

function bestFeasibleValue(values: number[], rule?: Record<string, unknown>) {
  if (!values.length) return null;
  const lower = numericValue(rule?.lower);
  const upper = numericValue(rule?.upper);
  if (upper !== null && lower === null) return Math.min(...values);
  if (lower !== null && upper === null) return Math.max(...values);
  if (lower !== null && upper !== null) return values.reduce((best, value) => {
    const margin = Math.min((value - lower) / Math.max(Math.abs(lower), 1), (upper - value) / Math.max(Math.abs(upper), 1));
    const bestMargin = Math.min((best - lower) / Math.max(Math.abs(lower), 1), (upper - best) / Math.max(Math.abs(upper), 1));
    return margin > bestMargin ? value : best;
  });
  return values[values.length - 1];
}

function VisualizationPanel({ data, rules, result }: { data?: TabularResponse; rules?: unknown[]; result?: RunData['result'] }) {
  const [metricKey, setMetricKey] = useState<string>(VISUAL_METRICS[0].key);
  const availableMetrics = useMemo(() => availableVisualMetrics(data), [data]);
  const effectiveMetricKey = availableMetrics.some((item) => item.key === metricKey) ? metricKey : availableMetrics[0]?.key;
  const currentMetric = availableMetrics.find((item) => item.key === effectiveMetricKey);
  useEffect(() => { if (effectiveMetricKey && effectiveMetricKey !== metricKey) setMetricKey(effectiveMetricKey); }, [effectiveMetricKey, metricKey]);
  if (!currentMetric || !effectiveMetricKey) return <div className="panel-scroll"><Empty description="工具尚未输出可绘制的数值指标" /></div>;
  const rule = (rules ?? []).find((item) => item && typeof item === 'object' && (item as Record<string, unknown>).metric === effectiveMetricKey) as Record<string, unknown> | undefined;
  const unit = String(rule?.unit || currentMetric.unit); const threshold = numericValue(rule?.upper ?? rule?.lower);
  const rounds = [...new Set((data?.rows ?? []).map((row) => row.round_index ?? 0))].sort((a, b) => a - b);
  const comparisons = rounds.map((round) => {
    const rows = (data?.rows ?? []).filter((row) => (row.round_index ?? 0) === round);
    const successfulRows = rows.filter((row) => evaluationState(row) !== 'calculation_failed');
    const feasibleRows = successfulRows.filter((row) => evaluationState(row) === 'feasible');
    const values = successfulRows.map((row) => numericValue(metricValue(row, effectiveMetricKey))).filter((value): value is number => value !== null);
    const feasibleValues = feasibleRows.map((row) => numericValue(metricValue(row, effectiveMetricKey))).filter((value): value is number => value !== null);
    return { round, attempted: rows.length, successful: successfulRows.length, feasible: feasibleRows.length, average: values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null, best: bestFeasibleValue(feasibleValues, rule), feasibleRate: successfulRows.length ? (feasibleRows.length / successfulRows.length) * 100 : 0 };
  });
  return <div className="panel-scroll"><div className="detail-section"><h3>输出指标趋势</h3><div className="viz-metric-tabs">{availableMetrics.map((item) => <button key={item.key} type="button" className={`viz-metric-tab ${effectiveMetricKey === item.key ? 'active' : ''}`} onClick={() => setMetricKey(item.key)}>{item.label}</button>)}</div></div>
    <LineChart title={`${currentMetric.label} · 随评估点变化`} unit={unit} threshold={threshold} series={metricSeries(data, effectiveMetricKey)} rules={rules} />
    <div className="detail-section"><h3>最新评估值</h3><LatestMetricValues data={data} metricKey={effectiveMetricKey} unit={unit} /></div>
    <div className="detail-section"><h3>最优可行方案值</h3><RecommendedMetricValues result={result} metricKey={effectiveMetricKey} unit={unit} /></div>
    <div className="detail-section"><h3>逐轮对比</h3><div className="engineering-table-wrap"><table className="engineering-table"><thead><tr><th>轮次</th><th>尝试</th><th>成功</th><th>可行</th><th>成功结果可行率</th><th>平均值</th><th>可行最优值</th></tr></thead><tbody>{comparisons.map((item) => <tr key={item.round}><td>第 {item.round} 轮</td><td>{item.attempted}</td><td>{item.successful}</td><td>{item.feasible}</td><td>{item.feasibleRate.toFixed(1)}%</td><td>{item.average === null ? '—' : `${item.average.toFixed(4)} ${unit}`}</td><td>{item.best === null ? '—' : `${item.best.toFixed(4)} ${unit}`}</td></tr>)}</tbody></table></div></div>
  </div>;
}

function ToolOutputPanel({
  progress,
  candidatePoints,
  evaluations,
  health,
}: {
  progress?: Progress;
  candidatePoints?: TabularResponse;
  evaluations?: TabularResponse;
  health?: Health | null;
}) {
  const evaluatorResponse = health?.evaluator?.response;
  const tools = [
    {
      name: 'THNL 优化容器',
      detail: health?.image?.tags?.[0] || (health?.image?.exists ? '镜像已加载' : '镜像未加载'),
      ready: Boolean(health?.docker?.reachable && health?.image?.exists),
    },
    {
      name: '1D_Design.exe',
      detail: evaluatorResponse?.exe_exists ? '一维设计软件已连接' : 'Evaluator 未连接',
      ready: Boolean(health?.evaluator?.reachable && evaluatorResponse?.exe_exists),
    },
    {
      name: '模型配置',
      detail: health?.config_files?.model_configured ? '模型地址与密钥已配置' : '模型未配置',
      ready: Boolean(health?.config_files?.model_configured),
    },
  ];
  const rounds = [...new Set((evaluations?.rows ?? []).map((row) => row.round_index ?? 0))].sort((a, b) => a - b);
  const roundSummaries = rounds.map((round) => {
    const outputRows = (evaluations?.rows ?? []).filter((row) => (row.round_index ?? 0) === round);
    const inputRows = (candidatePoints?.rows ?? []).filter((row) => (row.round_index ?? 0) === round);
    return { round, input: inputRows.length, output: outputRows.length, successful: outputRows.filter((row) => evaluationState(row) !== 'calculation_failed').length, feasible: outputRows.filter((row) => evaluationState(row) === 'feasible').length };
  });

  return (
    <div className="panel-scroll">
      <div className="detail-section">
        <h3>已接入工具</h3>
        <div className="tool-output-list">
          {tools.map((tool) => (
            <div className={`tool-output-item ${tool.ready ? 'ready' : 'missing'}`} key={tool.name}>
              <span className="tool-output-dot" />
              <div>
                <strong>{tool.name}</strong>
                <small>{tool.detail}</small>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="detail-section">
        <h3>本次工具执行</h3>
        <dl>
          <div><dt>当前阶段</dt><dd>{executionStateText(progress?.phase)}</dd></div>
          <div><dt>优化轮次</dt><dd>{progress?.round_index ?? 0}</dd></div>
          <div><dt>当前评估</dt><dd>{executionStateText(progress?.current_evaluation?.state)}</dd></div>
          <div><dt>当前候选</dt><dd>{progress?.current_evaluation?.candidate_id || progress?.latest_proposal?.candidate_id || '—'}</dd></div>
          <div><dt>本轮评估点</dt><dd>{progress?.current_evaluation?.result_count ?? 0}</dd></div>
          <div><dt>本轮可行方案</dt><dd>{progress?.current_evaluation?.feasible_result_count ?? 0}</dd></div>
        </dl>
        {progress?.latest_proposal?.reason && (
          <div className="tool-reason">
            <strong>推荐理由</strong>
            <ul>{splitReason(progress.latest_proposal.reason).map((reason, index) => <li key={index}>{reason}</li>)}</ul>
          </div>
        )}
      </div>
      <div className="detail-section"><h3>逐轮工具输入与输出摘要</h3><dl>{roundSummaries.map((item) => <div key={item.round}><dt>第 {item.round} 轮</dt><dd>输入 {item.input} · 输出 {item.output} · 成功 {item.successful} · 可行 {item.feasible}</dd></div>)}</dl></div>
      <details className="advanced-details"><summary>高级详情：内部配置</summary><dl><div><dt>1D_Design.exe 路径</dt><dd>{evaluatorResponse?.exe_path || '未连接'}</dd></div><div><dt>THNL 镜像</dt><dd>{health?.image?.tags?.[0] || '—'}</dd></div></dl></details>
    </div>
  );
}

function parameterCoverage(data: TabularResponse | undefined, parameterName: string) {
  const valuesByRound = new Map<number, Set<string>>();
  const numericValues: number[] = [];
  const allValues = new Set<string>();
  const target = `input.${parameterName.replace(/^input\./, '')}`;
  for (const row of data?.rows ?? []) {
    const entry = Object.entries(row.values ?? {}).find(([key]) => key === target || key.replace(/^input\./, '') === parameterName.replace(/^input\./, ''));
    if (!entry || entry[1] === null || entry[1] === undefined || String(entry[1]).trim() === '') continue;
    const text = String(entry[1]);
    const round = row.round_index ?? 0;
    allValues.add(text);
    if (!valuesByRound.has(round)) valuesByRound.set(round, new Set());
    valuesByRound.get(round)?.add(text);
    const numeric = numericValue(entry[1]);
    if (numeric !== null) numericValues.push(numeric);
  }
  const rounds = [...valuesByRound.entries()].sort(([left], [right]) => left - right);
  const range = numericValues.length
    ? `${Math.min(...numericValues)} – ${Math.max(...numericValues)}`
    : allValues.size ? [...allValues].slice(0, 3).join('、') : '未采样';
  const status = allValues.size === 0 ? '未采样' : allValues.size === 1 ? '仅单值' : `${allValues.size} 个实际值`;
  return { count: allValues.size, range, status, rounds: rounds.map(([round, values]) => `第${round}轮 ${values.size}值`).join(' · ') || '—' };
}

function ParametersPanel({ spec, result, evaluations }: { spec?: RunData['spec']; result?: RunData['result']; evaluations?: TabularResponse }) {
  const fixed = flattenFixedInput(spec?.fixed_input ?? {}).filter((item) => item.path && !item.path.endsWith('.cooling'));
  const candidates = spec?.candidate_parameters ?? [];
  return <div className="panel-scroll">
    <div className="detail-section"><h3>固定输入</h3><div className="engineering-table-wrap"><table className="engineering-table"><thead><tr><th>参数名称</th><th>符号</th><th>当前值</th><th>单位</th></tr></thead><tbody>{fixed.map((item) => { const meta = parameterMeta(item.path); return <tr key={item.path}><td>{meta.label}</td><td>{meta.symbol}</td><td>{valueText(item.value)}</td><td>{meta.unit}</td></tr>; })}</tbody></table></div></div>
    {spec?.parameter_validation && <div className={`parameter-validation ${spec.parameter_validation.passed ? 'passed' : 'failed'}`}>{spec.parameter_validation.passed ? <IconCheckCircle /> : <IconCloseCircle />}<span>{spec.parameter_validation.message}</span></div>}
    {spec?.constraint_validation && <div className={`parameter-validation ${spec.constraint_validation.passed ? 'passed' : 'failed'}`}>{spec.constraint_validation.passed ? <IconCheckCircle /> : <IconCloseCircle />}<span>{spec.constraint_validation.message}</span></div>}
    <div className="detail-section"><h3>{result?.ready ? '优化变量与最终取值' : '待推荐参数'}</h3><div className="engineering-table-wrap"><table className="engineering-table parameter-summary-table"><thead><tr><th>参数</th><th>取值范围</th><th>单位</th><th>最终推荐值</th></tr></thead><tbody>{candidates.map((candidate, index) => {
      const item = typeof candidate === 'object' ? candidate : { name: String(candidate) }; const name = String(item.name || ''); const meta = parameterMeta(name, item.raw_name); const bounds = item.bounds && typeof item.bounds === 'object' ? item.bounds as Record<string, unknown> : {};
      return <tr key={`${name}-${index}`}><td><strong>{String(item.raw_name || meta.label)}</strong><small>{meta.symbol}</small></td><td>{valueText(bounds.lower)} – {valueText(bounds.upper)}</td><td>{meta.unit}</td><td>{result?.ready ? valueText(recommendedInputValue(result, name)) : '待优化'}</td></tr>;
    })}</tbody></table></div></div>
    <div className="detail-section"><h3>实际探索覆盖</h3><p>“候选参数”表示允许优化；下表展示它在本次实际评估点中是否真正变化。</p><div className="engineering-table-wrap"><table className="engineering-table"><thead><tr><th>参数</th><th>实际范围</th><th>唯一取值</th><th>逐轮覆盖</th></tr></thead><tbody>{candidates.map((candidate, index) => {
      const item = typeof candidate === 'object' ? candidate : { name: String(candidate) }; const name = String(item.name || ''); const coverage = parameterCoverage(evaluations, name);
      return <tr key={`coverage-${name}-${index}`}><td>{String(item.raw_name || parameterMeta(name).label)}</td><td>{coverage.range}</td><td>{coverage.status}</td><td>{coverage.rounds}</td></tr>;
    })}</tbody></table></div></div>
    <div className="detail-section"><h3>判定条件</h3><ul>{(spec?.objective?.rules ?? []).map((rule, index) => <li key={`${index}-${objectiveRuleText(rule)}`}>{objectiveRuleText(rule)}</li>)}</ul></div>
    <details className="advanced-details"><summary>技术详情：参数键、优先级与原始数据</summary><div className="engineering-table-wrap"><table className="engineering-table"><thead><tr><th>中文名称</th><th>底层参数键</th><th>优先级</th></tr></thead><tbody>{candidates.map((candidate, index) => { const item = typeof candidate === 'object' ? candidate : { name: String(candidate) }; const name = String(item.name || ''); const meta = parameterMeta(name, item.raw_name); return <tr key={`technical-${name}-${index}`}><td>{String(item.raw_name || meta.label)}</td><td><code>{name}</code></td><td>{valueText(item.priority)}</td></tr>; })}</tbody></table></div><pre className="preview-pre">{JSON.stringify({ fixed_input: spec?.fixed_input, candidate_parameters: candidates }, null, 2)}</pre></details>
  </div>;
}

function Metric({ label, value, tone }: { label: string; value: unknown; tone?: string }) {
  return (
    <div className={`metric-card ${tone ?? ''}`}>
      <span>{label}</span>
      <strong>{valueText(value)}</strong>
    </div>
  );
}

function ReadinessItem({ label, ready, detail }: { label: string; ready?: boolean; detail: string }) {
  return (
    <div className={`readiness-item ${ready ? 'ready' : 'missing'}`}>
      {ready ? <IconCheckCircle /> : <IconCloseCircle />}
      <div><strong>{label}</strong><span>{detail}</span></div>
    </div>
  );
}

function formatBytes(size?: number) {
  if (size == null) return '—';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

function previewContentMarkup(data: FileContent | null) {
  if (!data) return null;
  if (data.type === 'binary') {
    return <Empty description="二进制文件无法预览，请下载后查看。" />;
  }
  if (data.too_large) {
    return <div className="preview-note">文件过大，已省略预览。请下载后查看完整内容。</div>;
  }
  if (data.type === 'csv') {
    return (
      <div className="preview-table-wrap">
        <table className="preview-table">
          <thead><tr>{(data.columns ?? []).map((column) => <th key={column}>{column}</th>)}</tr></thead>
          <tbody>{(data.rows ?? []).map((row, index) => (
            <tr key={index}>{(data.columns ?? []).map((column) => <td key={column}>{row[column] ?? ''}</td>)}</tr>
          ))}</tbody>
        </table>
      </div>
    );
  }
  if (data.type === 'json') {
    return <pre className="preview-pre">{JSON.stringify(data.content, null, 2)}</pre>;
  }
  return <pre className="preview-pre">{String(data.content ?? '')}</pre>;
}

const TEXT_ATTACHMENT_SUFFIXES = new Set(['.txt', '.md', '.markdown', '.json', '.csv', '.log']);

async function readAttachmentFile(file: File): Promise<Attachment> {
  const suffix = `.${(file.name.split('.').pop() || '').toLowerCase()}`;
  const textLike = file.type.startsWith('text/')
    || file.type === 'application/json'
    || file.type === 'text/csv'
    || TEXT_ATTACHMENT_SUFFIXES.has(suffix);
  if (!textLike || file.size > 2 * 1024 * 1024) {
    return { name: file.name, content_type: file.type || 'binary' };
  }
  try {
    const content = (await file.text()).slice(0, 20000);
    return { name: file.name, content, content_type: file.type || 'text' };
  } catch {
    return { name: file.name, content_type: file.type || 'binary' };
  }
}

function FileList({ files, runId, api, inline = false }: { files?: WorkspaceFile[]; runId: string; api: ThnlApi; inline?: boolean }) {
  const [preview, setPreview] = useState<{ file: WorkspaceFile; data: FileContent | null; loading: boolean } | null>(null);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>(() => {
    const next: Record<string, boolean> = {};
    (files ?? []).forEach((file) => {
      if (file.collapsed) next[file.path] = true;
    });
    return next;
  });

  if (!files?.length) return <Empty description="暂无成果文件" />;

  const groups = [
    { key: '最终设计成果', title: '最终设计成果', items: files.filter((file) => file.category === '最终设计成果') },
    { key: '迭代数据', title: '迭代数据', items: files.filter((file) => file.category === '迭代数据') },
    { key: '配置与运行日志', title: '配置与运行日志', items: files.filter((file) => file.category === '配置与运行日志') },
  ].filter((group) => group.items.length);

  const sortFiles = (items: WorkspaceFile[]) => [...items].sort((a, b) => {
    if (Boolean(a.pinned) !== Boolean(b.pinned)) return a.pinned ? -1 : 1;
    return String(b.modified_at || b.mtime || '').localeCompare(String(a.modified_at || a.mtime || ''));
  });

  async function openPreview(file: WorkspaceFile) {
    setPreview({ file, data: null, loading: true });
    try {
      const data = await api.content(runId, file.path);
      setPreview({ file, data, loading: false });
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
      setPreview(null);
    }
  }

  return (
    <div className="file-groups">
      {groups.map((group) => (
        <div className="file-group" key={group.key}>
          <div className="file-group-title"><h3>{group.title}</h3><span>{group.items.length}</span></div>
          <div className="file-list">
            {sortFiles(group.items).map((file) => {
              const isCollapsed = Boolean(collapsed[file.path]);
              if (file.collapsed && isCollapsed) {
                return (
                  <button className="file-row file-row-collapsed" key={file.path} type="button" onClick={() => setCollapsed((previous) => ({ ...previous, [file.path]: false }))}>
                    <span className="file-icon"><IconFile /></span>
                    <span className="file-copy">
                      <strong>{file.display_name || file.name || file.path.split('/').pop()}</strong>
                      <small>{file.type} · {formatBytes(file.size)} · {formatTime(file.modified_at || file.mtime)}</small>
                    </span>
                    <span className="file-expand">展开</span>
                  </button>
                );
              }
              return (
                <div className={`file-row ${file.pinned ? 'pinned' : ''}`} key={file.path}>
                  <span className="file-icon"><IconFile /></span>
                  <span className="file-copy">
                    <strong>{file.display_name || file.name || file.path.split('/').pop()}{file.pinned ? ' · 置顶' : ''}</strong>
                    <small>{file.path}</small>
                    <small>{file.type} · {formatBytes(file.size)} · {formatTime(file.modified_at || file.mtime)}</small>
                  </span>
                  <span className="file-actions">
                    <Button size="mini" onClick={() => void openPreview(file)}>预览</Button>
                    <a href={api.fileUrl(runId, file.path)} target="_blank" rel="noreferrer">下载</a>
                    {file.collapsed && <Button size="mini" type="text" onClick={() => setCollapsed((previous) => ({ ...previous, [file.path]: true }))}>折叠</Button>}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      ))}

      {inline && preview && (
        <div className="inline-file-preview">
          <div className="inline-file-preview-head">
            <strong>{preview.file.display_name || preview.file.name}</strong>
            <Button size="mini" onClick={() => setPreview(null)}>关闭</Button>
          </div>
          {preview.loading ? <Spin className="preview-loading" /> : previewContentMarkup(preview.data)}
        </div>
      )}

      {!inline && (
        <Modal
          title={preview ? `${preview.file.display_name || preview.file.name}` : '文件预览'}
          visible={Boolean(preview)}
          onCancel={() => setPreview(null)}
          footer={null}
          autoFocus={false}
          style={{ width: 'min(920px, 92vw)' }}
        >
          {preview?.loading ? <Spin className="preview-loading" /> : previewContentMarkup(preview?.data ?? null)}
        </Modal>
      )}
    </div>
  );
}

function KnowledgeManager({ api }: { api: ThnlApi }) {
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<Array<KnowledgeSource & { content?: string }>>([]);
  const [preview, setPreview] = useState<{ name: string; content: string } | null>(null);
  const uploadRef = useRef<HTMLInputElement | null>(null);

  const refresh = useCallback(async () => {
    try { setDocuments(await api.listKnowledgeDocuments()); }
    catch (cause) { Message.error(cause instanceof Error ? cause.message : String(cause)); }
    finally { setLoading(false); }
  }, [api]);
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => { const timer = window.setInterval(() => void refresh(), 3000); return () => window.clearInterval(timer); }, [refresh]);

  async function upload(files: FileList) {
    setUploading(true);
    try {
      for (const file of Array.from(files)) {
        await api.uploadKnowledgeDocument(file.name, await fileToBase64(file), '本地上传', 'aerospace');
      }
      Message.success('文档已上传，正在建立索引');
      await refresh();
    } catch (cause) { Message.error(cause instanceof Error ? cause.message : String(cause)); }
    finally { setUploading(false); }
  }

  async function search() {
    if (!query.trim()) return;
    setSearching(true);
    try { setResults((await api.searchKnowledge(query.trim(), 8)).items); }
    catch (cause) { Message.error(cause instanceof Error ? cause.message : String(cause)); }
    finally { setSearching(false); }
  }

  const indexed = documents.filter((item) => item.status === 'indexed').length;
  const processing = documents.filter((item) => item.status === 'processing' || item.status === 'pending').length;
  return <div className="knowledge-page">
    <div className="knowledge-hero"><div><span>资料管理与检索</span><h2>管理专业书籍、技术文档与知识检索来源</h2></div><Button type="primary" icon={<IconPlus />} loading={uploading} onClick={() => uploadRef.current?.click()}>上传文档</Button><input ref={uploadRef} hidden multiple type="file" accept=".txt,.md,.markdown,.json,.csv,.pdf,.docx" onChange={(event) => { if (event.target.files) void upload(event.target.files); event.target.value = ''; }} /></div>
    <div className="knowledge-stats"><Metric label="文档总数" value={documents.length} /><Metric label="已索引" value={indexed} tone="success" /><Metric label="处理中" value={processing} /><Metric label="失败" value={documents.filter((item) => item.status === 'failed').length} /></div>
    <div className="knowledge-grid">
      <section className="knowledge-card"><div className="knowledge-section-heading"><div><h3>文档列表</h3><p>支持 PDF、DOCX、Markdown、文本、JSON 和 CSV</p></div><Button size="small" icon={<IconRefresh />} onClick={() => void refresh()}>刷新</Button></div>
        {loading ? <Spin /> : documents.length ? <div className="knowledge-document-list">{documents.map((document) => <div className="knowledge-document" key={document.document_id}><span className="file-icon"><IconFile /></span><div className="knowledge-document-copy"><strong>{document.name}</strong><small>{document.type} · {formatBytes(document.size)} · {document.source || '未知来源'} · {document.chunk_count || 0} 个片段</small>{document.error && <em>{document.error}</em>}</div><Tag color={document.status === 'indexed' ? 'green' : document.status === 'failed' ? 'red' : 'arcoblue'}>{document.status === 'indexed' ? '已索引' : document.status === 'failed' ? '失败' : '处理中'}</Tag><div className="knowledge-document-actions"><Button size="mini" onClick={async () => { const data = await api.previewKnowledgeDocument(document.document_id); setPreview({ name: document.name, content: data.content }); }}>预览</Button><Button size="mini" onClick={async () => { await api.reindexKnowledgeDocument(document.document_id); await refresh(); }}>重新索引</Button><Button size="mini" status="danger" onClick={async () => { if (!window.confirm(`确定删除“${document.name}”吗？`)) return; await api.deleteKnowledgeDocument(document.document_id); await refresh(); }}>删除</Button></div></div>)}</div> : <Empty description="尚未上传知识文档" />}
      </section>
      <section className="knowledge-card"><div className="knowledge-section-heading"><div><h3>检索测试</h3><p>检查问题能否命中正确书籍、章节和页码</p></div></div><div className="knowledge-search"><Input value={query} onChange={setQuery} placeholder="输入航天领域问题" onPressEnter={() => void search()} /><Button type="primary" icon={<IconSearch />} loading={searching} onClick={() => void search()}>检索</Button></div>
        <div className="knowledge-results">{results.map((result, index) => <details key={`${result.chunk_id}-${index}`}><summary><strong>{result.book_title || result.title}</strong><span>{[result.chapter, result.page ? `第${result.page}页` : '', result.relevance != null ? `相关度 ${result.relevance}` : ''].filter(Boolean).join(' · ')}</span></summary><p>{result.content || result.snippet}</p></details>)}{query && !searching && !results.length && <Empty description="尚无检索结果" />}</div>
      </section>
    </div>
    <Modal title={preview?.name || '文档预览'} visible={Boolean(preview)} onCancel={() => setPreview(null)} footer={null}><pre className="preview-pre">{preview?.content}</pre></Modal>
  </div>;
}

function summarizeStepDetail(detail?: string) {
  const text = String(detail || '').trim();
  if (!text) return '无输出';
  try {
    const parsed = JSON.parse(text) as unknown;
    if (Array.isArray(parsed)) return `数组 ${parsed.length} 项`;
    if (parsed && typeof parsed === 'object') {
      const record = parsed as Record<string, unknown>;
      if ('ok' in record) {
        const tool = record.tool ? ` · ${String(record.tool)}` : '';
        const command = record.command ? ` · ${String(record.command)}` : '';
        return `ok=${String(record.ok)}${tool}${command}`;
      }
      const keys = Object.keys(record);
      if (keys.length) {
        return keys
          .slice(0, 4)
          .map((key) => `${key}=${String(record[key]).slice(0, 50)}`)
          .join(' · ')
          .slice(0, 200);
      }
    }
  } catch {
    // detail may be a truncated or non-JSON log tail
  }
  const okMatch = text.match(/"ok"\s*:\s*(true|false)/i);
  const toolMatch = text.match(/"tool"\s*:\s*"([^"]+)"/i);
  const commandMatch = text.match(/"command"\s*:\s*"([^"]+)"/i);
  if (okMatch || toolMatch) {
    return [okMatch ? `ok=${okMatch[1]}` : '', toolMatch?.[1] || '', commandMatch?.[1] || '']
      .filter(Boolean)
      .join(' · ');
  }
  const firstLine = text.split(/\r?\n/).find((line) => line.trim()) || text;
  return firstLine.length > 180 ? `${firstLine.slice(0, 180)}…` : firstLine;
}

class ToolResultBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error) {
    console.error('tool result render failed', error);
  }

  render() {
    if (this.state.failed) {
      return <div className="tool-result-fallback">该工具结果展示失败，后台运算不会受影响。刷新页面后可重新加载历史结果。</div>;
    }
    return this.props.children;
  }
}

const PHASE2_TOOLS = [
  { key: 'OneDesign', label: 'OneDesign', description: '一维方案设计计算', names: ['one'], prefixes: [] },
  { key: 'BladeShape', label: 'BladeShape', description: '叶型几何映射与导出', names: ['cctx', 'shape'], prefixes: [] },
  { key: 'ChainIO', label: 'ChainIO', description: '截面提取与数据格式转换', names: ['sections'], prefixes: ['h15_'] },
  { key: 'S2', label: 'S2', description: 'S2 流面气动计算', names: ['s2'], prefixes: [] },
  { key: 'S1', label: 'S1', description: '多截面 S1 流面计算', names: [], prefixes: ['s1_'] },
  { key: 'STAN5', label: 'STAN5', description: '叶片表面换热与边界生成', names: ['boundary'], prefixes: ['stan5_'] },
  { key: 'CoolingThermal', label: 'CoolingThermal', description: '冷却结构与热分析', names: ['thermal'], prefixes: [] },
  { key: 'PlotResults', label: 'PlotResults', description: '结果图表与分析报告', names: ['plots'], prefixes: [] },
  { key: 'MAP', label: 'MAP', description: '独立三维气动分析支路', names: ['map'], prefixes: [] },
];

function summarizeToolSteps(steps: Phase2Step[]) {
  const summaries = steps
    .map((step) => summarizeStepDetail(step.detail))
    .filter((summary) => summary !== '无输出');
  return summaries.length ? Array.from(new Set(summaries)).join('；') : '无输出';
}

const REPORT_POLISH_CSS = `
body{max-width:1420px;margin:0 auto;padding:30px 26px 44px;font:15px/1.65 "Segoe UI","Microsoft YaHei",sans-serif;color:#22303f;background:#f4f7fb}
h1{margin:0 0 6px;font-size:25px;font-weight:600;letter-spacing:.3px;color:#12304f}
h2{margin:0 0 16px;padding:0 0 10px;font-size:17px;font-weight:600;color:#1b3a6b;border-bottom:2px solid #dbe7f8}
nav{position:sticky;top:0;z-index:9;display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 18px;padding:10px 0;background:linear-gradient(#f4f7fb 78%,rgba(244,247,251,0))}
nav a{display:inline-block;padding:5px 13px;border-radius:999px;background:#e9f1ff;color:#2f62d5;font-size:13px;text-decoration:none;transition:background .15s,color .15s}
nav a:hover{background:#2f62d5;color:#fff}
section{margin:0 0 22px;padding:20px 22px 6px;background:#fff;border:1px solid #e4ecf7;border-radius:14px;box-shadow:0 2px 8px rgba(27,58,107,.05)}
.grid{display:block;column-width:440px;column-gap:20px}
.grid>*{break-inside:avoid;page-break-inside:avoid;margin:0 0 18px}
figure{margin:0}
figure a{display:block}
img{display:block;width:100%;height:auto;background:#fff;border:1px solid #edf2f9;border-radius:10px}
figcaption{padding:7px 2px 0;color:#5f7085;font-size:12.5px;line-height:1.5}
.grid p{margin:0 0 18px}
.grid p a{display:inline-block;padding:7px 14px;border:1px solid #d8e6fb;border-radius:8px;background:#f6faff;color:#2f62d5;font-size:12.5px;text-decoration:none}
.grid p a:hover{background:#2f62d5;color:#fff;border-color:#2f62d5}
@media (max-width:860px){body{padding:20px 14px 30px}.grid{column-width:auto}section{padding:16px 14px 4px}}
@media print{body{padding:0;background:#fff}nav{display:none}section{border:0;box-shadow:none;padding:0;margin-bottom:18px}}
`;

function decorateReportHtml(html: string, baseHref?: string) {
  let next = html.replace(/\sloading=["']lazy["']/g, '');
  if (baseHref && !next.includes('<base ')) {
    const baseTag = `<base href="${baseHref}">`;
    next = next.includes('</title>') ? next.replace('</title>', `</title>${baseTag}`) : `${baseTag}${next}`;
  }
  const styleTag = `<style id="thnl-report-polish">${REPORT_POLISH_CSS}</style>`;
  const styleIndex = next.lastIndexOf('</style>');
  if (styleIndex >= 0) {
    const insertAt = styleIndex + '</style>'.length;
    next = `${next.slice(0, insertAt)}${styleTag}${next.slice(insertAt)}`;
  } else {
    next = next.includes('</title>') ? next.replace('</title>', `</title>${styleTag}`) : `${styleTag}${next}`;
  }
  return next;
}

const TOOL_REPORT_SECTIONS: Record<string, string[]> = {
  OneDesign: ['one'],
  BladeShape: ['shape'],
  ChainIO: [],
  S2: ['s2'],
  S1: ['s1'],
  STAN5: ['boundary'],
  CoolingThermal: ['thermal'],
  PlotResults: [],
  MAP: [],
};

const TOOL_REPORT_NOTES: Record<string, string> = {
  ChainIO: '该工具产出截面对比数据与 IBL/H15 中间文件，不生成独立图表；执行结果见上方结果摘要与工作目录。',
  PlotResults: '该工具负责汇总本次作业的全部图表并生成报告；图表已按产出工具归入各自模块，此处不重复展示。',
  MAP: 'MAP 为独立三维气动分析支路，与本次主链作业无数据依赖，本次未执行，无图表产出。',
};

const EXPORT_STATUS_TEXT: Record<string, string> = { succeeded: '成功', failed: '失败', running: '执行中', skipped: '跳过', pending: '待执行' };

function exportStatusClass(status: string) {
  if (status === 'succeeded' || status === 'skipped') return 'ok';
  if (status === 'failed') return 'fail';
  if (status === 'running') return 'run';
  return 'idle';
}

function escapeHtml(value: unknown) {
  return String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

const EXPORT_CSS = `
*{box-sizing:border-box}
body{margin:0;background:#f4f7fb;color:#22303f;font:14px/1.65 "Segoe UI","Microsoft YaHei",sans-serif}
.cover{max-width:1180px;margin:0 auto;padding:40px 28px 8px}
.eyebrow{margin:0 0 6px;color:#2f62d5;font-size:12px;letter-spacing:.18em}
.cover h1{margin:0 0 8px;font-size:27px;font-weight:600;color:#12304f}
.cover-sub{margin:0 0 22px;color:#6b7a8d;font-size:13px}
.cover-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:8px 22px;margin:0 0 18px;padding:16px 18px;background:#fff;border:1px solid #e4ecf7;border-radius:12px;font-size:13px}
.cover-grid span{color:#7d889b;margin-right:6px}
.cover-grid strong{color:#24324a;font-weight:600;word-break:break-all}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:8px 22px;margin:0 0 18px;padding:14px 18px;background:#eef5ff;border:1px solid #d8e6fb;border-radius:12px;font-size:13px;color:#24324a}
.cover-h2{margin:22px 0 10px;font-size:15px;color:#1b3a6b}
.status-table{width:100%;border-collapse:collapse;font-size:13px;background:#fff;border:1px solid #e4ecf7;border-radius:12px;overflow:hidden}
.status-table th{background:#e8eef8;padding:8px 12px;text-align:left;font-weight:600;color:#24324a;border-bottom:1px solid #d4e0ee}
.status-table td{padding:7px 12px;border-bottom:1px solid #eef2f8;color:#3d4a5c}
.status-table tr:last-child td{border-bottom:0}
.st-ok{color:#1f9d61;font-weight:600}.st-fail{color:#e5484d;font-weight:600}.st-run{color:#2f62d5;font-weight:600}.st-idle{color:#98a2b3;font-weight:600}
.toc{margin:0;padding-left:20px;font-size:13px;color:#3d4a5c}
.toc li{margin:0 0 4px}
.toc a{color:#2f62d5;text-decoration:none}
.tool-module{max-width:1180px;margin:0 auto 22px;padding:22px 24px 8px;background:#fff;border:1px solid #e4ecf7;border-radius:14px;box-shadow:0 2px 8px rgba(27,58,107,.05)}
.module-head{display:flex;align-items:flex-start;gap:14px;margin-bottom:12px;padding-bottom:12px;border-bottom:2px solid #dbe7f8}
.module-index{flex:0 0 auto;display:flex;align-items:center;justify-content:center;width:40px;height:40px;border-radius:10px;background:#2f62d5;color:#fff;font-size:15px;font-weight:600}
.module-title{flex:1;min-width:0}
.module-title h2{margin:0;font-size:18px;color:#12304f}
.module-title p{margin:2px 0 0;color:#7d889b;font-size:12px}
.module-status{flex:0 0 auto;padding:3px 12px;border-radius:999px;background:#eef5ff;color:#2f62d5;font-size:12px;font-weight:600}
.module-status.ok{background:#e8f7ee;color:#1f9d61}
.module-status.fail{background:#fdecec;color:#e5484d}
.module-meta{display:flex;flex-wrap:wrap;gap:8px 18px;margin:0 0 10px;color:#6b7a8d;font-size:12px}
.module-result{margin:0 0 14px;padding:10px 14px;background:#f7faff;border:1px solid #e4ecf7;border-left:3px solid #2f62d5;border-radius:8px;color:#3d4a5c;font-size:12.5px;word-break:break-word}
.module-result strong{display:block;margin-bottom:2px;color:#2f62d5;font-size:12px}
.module-note{margin:0 0 14px;padding:10px 14px;background:#fff8e8;border:1px solid #f2d49b;border-radius:8px;color:#8a5a12;font-size:12.5px}
.module-body{column-count:2;column-gap:18px}
.module-body figure{break-inside:avoid;page-break-inside:avoid;margin:0 0 16px}
.module-body img{display:block;width:100%;height:auto;background:#fff;border:1px solid #edf2f9;border-radius:10px}
.module-body figcaption{padding:6px 2px 0;color:#5f7085;font-size:12px;line-height:1.5}
.module-body p{break-inside:avoid;page-break-inside:avoid;margin:0 0 14px}
.module-body p a{display:inline-block;padding:7px 13px;border:1px solid #d8e6fb;border-radius:8px;background:#f6faff;color:#2f62d5;font-size:12px;text-decoration:none}
@media (max-width:860px){.module-body{column-count:1}}
@media print{
  @page{size:A4;margin:12mm 10mm}
  body{background:#fff}
  .cover{max-width:none;padding:0 0 4mm;break-after:page}
  .tool-module{max-width:none;margin:0;padding:0;border:0;border-radius:0;box-shadow:none;break-before:page}
  .tool-module:first-of-type{break-before:auto}
  .module-body{column-count:2;column-gap:6mm}
  .module-body img{max-height:86mm;object-fit:contain}
  .status-table{font-size:11px}
}
`;

function buildGroupedReportHtml(options: {
  reportHtml: string;
  baseHref: string;
  jobId: string;
  runId?: string;
  statusLabel: string;
  geometryMode?: string;
  finishedAt?: string;
  thermal?: ThermalSummary | null;
  tools: Array<{ key: string; label: string; description: string; status: string; duration: number | null; finishedAt?: string; stepCount: number; resultText: string }>;
}) {
  const { reportHtml, baseHref, jobId, runId, statusLabel, geometryMode, finishedAt, thermal, tools } = options;
  const parsed = new DOMParser().parseFromString(reportHtml, 'text/html');
  const modules = tools.map((tool, index) => {
    const ids = TOOL_REPORT_SECTIONS[tool.key] ?? [];
    const bodies = ids.map((id) => {
      const section = parsed.getElementById(id);
      if (!section) return '';
      const clone = section.cloneNode(true) as HTMLElement;
      clone.querySelector('h2')?.remove();
      clone.querySelectorAll('img').forEach((img) => img.removeAttribute('loading'));
      return clone.innerHTML.trim();
    }).filter(Boolean).join('\n');
    const figureCount = (bodies.match(/<figure/g) || []).length;
    const note = TOOL_REPORT_NOTES[tool.key];
    return `<section class="tool-module" id="tool-${escapeHtml(tool.key)}">
  <header class="module-head">
    <div class="module-index">${String(index + 1).padStart(2, '0')}</div>
    <div class="module-title"><h2>${escapeHtml(tool.label)}</h2><p>${escapeHtml(tool.description)}</p></div>
    <div class="module-status ${exportStatusClass(tool.status)}">${escapeHtml(EXPORT_STATUS_TEXT[tool.status] ?? tool.status)}</div>
  </header>
  <div class="module-meta"><span>执行记录 ${tool.stepCount} 项</span><span>累计耗时 ${tool.duration == null ? '—' : `${tool.duration.toFixed(2)} s`}</span><span>完成时间 ${tool.finishedAt ? formatTime(tool.finishedAt) : '—'}</span><span>图表 ${figureCount} 张</span></div>
  <div class="module-result"><strong>结果摘要</strong>${escapeHtml(tool.resultText)}</div>
  ${note ? `<div class="module-note">${escapeHtml(note)}</div>` : ''}
  ${bodies ? `<div class="module-body">${bodies}</div>` : ''}
</section>`;
  }).join('\n');
  const statusRows = tools.map((tool) => `<tr><td>${escapeHtml(tool.label)}</td><td>${escapeHtml(tool.description)}</td><td class="st-${exportStatusClass(tool.status)}">${escapeHtml(EXPORT_STATUS_TEXT[tool.status] ?? tool.status)}</td><td>${tool.stepCount}</td><td>${tool.duration == null ? '—' : `${tool.duration.toFixed(2)} s`}</td></tr>`).join('');
  const toc = tools.map((tool, index) => `<li><a href="#tool-${escapeHtml(tool.key)}">${String(index + 1).padStart(2, '0')} · ${escapeHtml(tool.label)} — ${escapeHtml(tool.description)}</a></li>`).join('');
  const metrics = thermal
    ? `<div class="metrics"><div><span>数值收敛</span>${thermal.numerically_converged ? '是' : '否'}</div><div><span>金属温度</span>${thermal.minimum_temperature_K == null || thermal.maximum_temperature_K == null ? '—' : `${thermal.minimum_temperature_K.toFixed(2)} – ${thermal.maximum_temperature_K.toFixed(2)} K`}</div><div><span>体积平均温度</span>${thermal.volume_average_temperature_K == null ? '—' : `${thermal.volume_average_temperature_K.toFixed(2)} K`}</div><div><span>冷气总流量</span>${thermal.total_coolant_kg_s == null ? '—' : `${thermal.total_coolant_kg_s.toFixed(6)} kg/s`}</div><div><span>工程验收</span>${thermal.engineering_accepted ? '通过' : '未通过（工具口径）'}</div></div>`
    : '';
  return `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<base href="${escapeHtml(baseHref)}">
<title>THNL 二阶段分析报告 ${escapeHtml(jobId)}</title>
<style>${EXPORT_CSS}</style>
</head><body>
<main class="cover">
  <p class="eyebrow">THNL · 二阶段高保真分析</p>
  <h1>涡轮叶片二阶段分析报告</h1>
  <p class="cover-sub">按 9 个工具分组导出，图表与执行结果严格归属各自工具模块</p>
  <div class="cover-grid">
    <div><span>作业 ID</span><strong>${escapeHtml(jobId)}</strong></div>
    <div><span>状态</span><strong>${escapeHtml(statusLabel)}</strong></div>
    <div><span>几何模式</span><strong>${escapeHtml(geometryMode || 'reference')}</strong></div>
    <div><span>完成时间</span><strong>${escapeHtml(finishedAt ? formatTime(finishedAt) : '—')}</strong></div>
    <div><span>导出时间</span><strong>${escapeHtml(new Date().toLocaleString('zh-CN'))}</strong></div>
    ${runId ? `<div><span>一维作业</span><strong>${escapeHtml(runId)}</strong></div>` : ''}
  </div>
  ${metrics}
  <h2 class="cover-h2">工具执行状态</h2>
  <table class="status-table"><thead><tr><th>工具</th><th>说明</th><th>状态</th><th>记录</th><th>耗时</th></tr></thead><tbody>${statusRows}</tbody></table>
  <h2 class="cover-h2">目录</h2>
  <ol class="toc">${toc}</ol>
</main>
${modules}
</body></html>`;
}

function Phase2RunCard({
  jobId,
  runId,
  timestamp,
  api,
}: {
  jobId: string;
  runId?: string;
  timestamp?: string;
  api: ThnlApi;
}) {
  const [job, setJob] = useState<Phase2Job | null>(null);
  const [health, setHealth] = useState<Phase2Health | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openTool, setOpenTool] = useState<string | null>(null);
  const [summary, setSummary] = useState<ThermalSummary | null>(null);
  const [showReport, setShowReport] = useState(false);
  const [exporting, setExporting] = useState<'html' | 'pdf' | null>(null);
  const [pdfHtml, setPdfHtml] = useState<string | null>(null);
  const [pdfVisible, setPdfVisible] = useState(false);
  const pdfFrameRef = useRef<HTMLIFrameElement | null>(null);
  const [reportHtml, setReportHtml] = useState<string | null>(null);
  const [reportLoading, setReportLoading] = useState(false);
  const terminal = Boolean(job && ['succeeded', 'failed', 'stopped'].includes(job.status));
  const toolGroups = useMemo(() => {
    const steps = job?.steps ?? [];
    return PHASE2_TOOLS.map((tool) => {
      const toolSteps = steps.filter((step) => tool.names.includes(step.name) || tool.prefixes.some((prefix) => step.name.startsWith(prefix)));
      const finished = toolSteps.length > 0 && toolSteps.every((step) => step.status === 'succeeded' || step.status === 'skipped');
      const status = toolSteps.some((step) => step.status === 'failed')
        ? 'failed'
        : toolSteps.some((step) => step.status === 'running')
          ? 'running'
          : finished
            ? toolSteps.every((step) => step.status === 'skipped') ? 'skipped' : 'succeeded'
            : 'pending';
      const duration = toolSteps.some((step) => step.duration_s != null)
        ? toolSteps.reduce((total, step) => total + (step.duration_s ?? 0), 0)
        : null;
      const finishedAt = toolSteps.reduce<string | undefined>((latest, step) => (
        step.finished_at && step.finished_at > (latest || '') ? step.finished_at : latest
      ), undefined);
      return { ...tool, steps: toolSteps, status, duration, finishedAt };
    });
  }, [job?.steps]);
  const mainToolGroups = toolGroups.filter((tool) => tool.key !== 'MAP');
  const completedTools = mainToolGroups.filter((tool) => tool.status === 'succeeded' || tool.status === 'skipped').length;
  const percent = job?.status === 'succeeded' ? 100 : Math.min(99, Math.round((completedTools / mainToolGroups.length) * 100));
  const statusInfo = job?.status === 'succeeded'
    ? { label: '已完成', color: 'green' }
    : job?.status === 'failed'
      ? { label: '失败', color: 'red' }
      : job?.status === 'queued'
        ? { label: '排队中', color: 'gray' }
        : job?.status === 'stopped'
          ? { label: '已停止', color: 'orange' }
          : { label: '执行中', color: 'arcoblue' };
  const currentTool = toolGroups.find((tool) => tool.status === 'running')?.label;
  const report = job?.report || '';
  const num = (value?: number, digits = 2) => (value == null ? '—' : value.toFixed(digits));

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const next = await api.phase2Analysis(jobId);
        if (!cancelled) {
          setJob(next);
          setError(null);
        }
      } catch (cause) {
        if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
      }
    }
    void load();
    const timer = window.setInterval(() => {
      if (!terminal) void load();
    }, 500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [api, jobId, terminal]);

  useEffect(() => {
    let cancelled = false;
    api.phase2Health()
      .then((value) => {
        if (!cancelled) setHealth(value);
      })
      .catch(() => {
        if (!cancelled) setHealth({ reachable: false });
      });
    return () => {
      cancelled = true;
    };
  }, [api]);

  useEffect(() => {
    if (!job || job.status !== 'succeeded' || summary) return;
    let cancelled = false;
    api.phase2Content(jobId, 'thermal/outputs/official/checks/result_summary.json')
      .then((value) => {
        if (!cancelled && value && typeof value === 'object') setSummary(value as ThermalSummary);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [api, job, jobId, summary]);

  useEffect(() => {
    if (!showReport || !report || reportHtml) return;
    let cancelled = false;
    setReportLoading(true);
    api.phase2ReportRaw(jobId, report)
      .then((html) => {
        if (!cancelled) setReportHtml(decorateReportHtml(html, api.phase2ReportUrl(jobId, report).replace(/[^/]*$/, '')));
      })
      .catch((cause) => {
        if (!cancelled) Message.error(cause instanceof Error ? cause.message : String(cause));
      })
      .finally(() => {
        if (!cancelled) setReportLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [api, jobId, report, reportHtml, showReport]);

  async function buildGroupedExportHtml() {
    if (!report) throw new Error('本次作业没有可导出的报告');
    const raw = await api.phase2ReportRaw(jobId, report);
    return buildGroupedReportHtml({
      reportHtml: raw,
      baseHref: api.phase2ReportUrl(jobId, report).replace(/[^/]*$/, ''),
      jobId,
      runId,
      statusLabel: statusInfo.label,
      geometryMode: job?.geometry_mode,
      finishedAt: job?.finished_at || undefined,
      thermal: summary,
      tools: toolGroups.map((tool) => ({
        key: tool.key,
        label: tool.label,
        description: tool.description,
        status: tool.status,
        duration: tool.duration,
        finishedAt: tool.finishedAt,
        stepCount: tool.steps.length,
        resultText: (() => {
          if (!tool.steps.length) {
            return tool.key === 'MAP' ? '独立支路 · 本次主链作业未执行' : '本次作业未产生该工具输出';
          }
          const text = summarizeToolSteps(tool.steps);
          if (!/["{}\\]/.test(text) && text.length <= 120) return text;
          const ok = tool.steps.filter((step) => step.status === 'succeeded').length;
          return `${tool.steps.length} 项执行记录（成功 ${ok} 项），完整输出见工具卡展开详情`;
        })(),
      })),
    });
  }

  async function inlineReportImages(html: string) {
    if (!report) return html;
    const imgRegex = /<img([^>]*?)src="([^"]+)"([^>]*?)>/g;
    const replacements: Array<{ start: number; end: number; text: string }> = [];
    let match: RegExpExecArray | null;
    while ((match = imgRegex.exec(html)) !== null) {
      const [full, beforeSrc, src, afterSrc] = match;
      if (/^(data:|https?:)?\/\//i.test(src) || src.startsWith('data:')) continue;
      try {
        const { blob, contentType } = await api.phase2ReportAsset(jobId, report, src);
        const bytes = new Uint8Array(await blob.arrayBuffer());
        let binary = '';
        const chunkSize = 0x8000;
        for (let offset = 0; offset < bytes.length; offset += chunkSize) {
          binary += String.fromCharCode.apply(null, Array.from(bytes.subarray(offset, offset + chunkSize)));
        }
        replacements.push({
          start: match.index,
          end: match.index + full.length,
          text: `<img${beforeSrc}src="data:${contentType};base64,${btoa(binary)}"${afterSrc}>`,
        });
      } catch {
        // 单张图片失败时保留原地址，不阻断整体导出
      }
    }
    let next = html;
    for (let index = replacements.length - 1; index >= 0; index -= 1) {
      const item = replacements[index];
      next = next.slice(0, item.start) + item.text + next.slice(item.end);
    }
    return next;
  }

  async function exportReportHtml() {
    if (exporting) return;
    setExporting('html');
    try {
      const grouped = await buildGroupedExportHtml();
      const html = await inlineReportImages(grouped);
      const url = URL.createObjectURL(new Blob([html], { type: 'text/html;charset=utf-8' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = `THNL-Phase2-${jobId.replace(/[^a-zA-Z0-9_-]/g, '_')}-九工具分组报告.html`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 60000);
      Message.success('已导出按工具分组的 HTML 报告');
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setExporting(null);
    }
  }

  async function exportReportPdf() {
    if (exporting) return;
    setExporting('pdf');
    try {
      const grouped = await buildGroupedExportHtml();
      const filename = `THNL-Phase2-${jobId.replace(/[^a-zA-Z0-9_-]/g, '_')}-九工具分组报告.pdf`;
      try {
        const html = await inlineReportImages(grouped);
        const blob = await api.phase2PdfExport(html, filename);
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 60000);
        Message.success('已直接导出 PDF 文件，无需进入打印流程');
        return;
      } catch (cause) {
        // 后端 PDF 生成不可用时回退到打印预览方案，保证导出能力不中断
        Message.warning(`后端 PDF 生成失败（${cause instanceof Error ? cause.message : String(cause)}），已切换为打印预览导出`);
        setPdfHtml(grouped);
        setPdfVisible(true);
      }
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setExporting(null);
    }
  }

  function printPdfPreview() {
    const win = pdfFrameRef.current?.contentWindow;
    if (!win) {
      Message.error('打印文档尚未就绪，请稍候重试');
      return;
    }
    win.focus();
    win.print();
  }

  return (
    <div className="message-row assistant-message">
      <div className="message-avatar robot"><IconRobot /></div>
      <div className="message-stack">
        <small className="message-time">{formatTime(timestamp || job?.created_at)}</small>
        <div className="message-bubble">
          <div className="message-author">WuShi <span>二阶段分析 · 9 个工具</span></div>
          <div className={`tool-card phase2-card ${job?.status === 'failed' ? 'tool-failed' : ''}`}>
            <div className="tool-card-header">
              <div className="tool-logo"><IconCode /></div>
              <div className="tool-title"><strong>THNL · 二阶段高保真分析</strong><span>Phase2 · {jobId}</span></div>
              <Tag color={statusInfo.color}>{statusInfo.label}</Tag>
            </div>
            <div className="tool-progress">
              <div className="progress-copy"><span>主链工具进度（MAP 独立计算）</span><strong>{percent}%</strong></div>
              <ArcoProgress percent={percent} showText={false} color={job?.status === 'failed' ? '#e5484d' : '#2f62d5'} />
            </div>
            <div className="tool-stats">
              <div><span>已完成主链工具</span><strong>{completedTools} / {mainToolGroups.length}</strong></div>
              <div><span>当前工具</span><strong>{currentTool || (job?.status === 'succeeded' ? '全部完成' : job?.status === 'failed' ? '已终止' : '准备中')}</strong></div>
              <div><span>几何模式</span><strong>{job?.geometry_mode || 'reference'}</strong></div>
              <div><span>一维作业</span><strong>{runId || '—'}</strong></div>
            </div>
            {(error || job?.error) && <div className="tool-error"><IconCloseCircle />{error || job?.error}</div>}
            {summary && (
              <div className="phase2-thermal-summary">
                <div className="phase2-thermal-head">
                  <strong>热分析摘要</strong>
                  <Tag color={summary.numerically_converged ? 'green' : 'red'}>{summary.numerically_converged ? '数值收敛' : '未收敛'}</Tag>
                </div>
                <div className="phase2-metric-grid">
                  <div><span>金属温度范围</span><strong>{num(summary.minimum_temperature_K)} – {num(summary.maximum_temperature_K)} K</strong></div>
                  <div><span>体积平均温度</span><strong>{num(summary.volume_average_temperature_K)} K</strong></div>
                  <div><span>冷气总流量</span><strong>{num(summary.total_coolant_kg_s, 6)} kg/s</strong></div>
                  <div><span>工程验收</span><strong>{summary.engineering_accepted ? '通过' : '未通过（工具口径）'}</strong></div>
                </div>
              </div>
            )}
            <div className="phase2-tool-list">
              {toolGroups.map((tool) => {
                const embedded = health?.response?.tools?.[tool.key];
                const missingAssets = health?.response?.assets?.[tool.key];
                const environment = !health
                  ? '正在检查工具与资产……'
                  : !health.reachable
                    ? '工具服务不可达，嵌入与资产状态未知'
                    : [
                        embedded == null ? '嵌入状态未知' : embedded ? '工具已嵌入' : '工具缺失',
                        missingAssets == null ? '资产状态未知' : missingAssets.length ? `缺失 ${missingAssets.length} 项资产` : '资产完整',
                        tool.key === 'MAP'
                          ? health.response?.map_library_configured == null
                            ? '叶型库状态未知'
                            : health.response.map_library_configured ? '叶型库已配置' : '叶型库未配置'
                          : '',
                      ].filter(Boolean).join(' · ');
                const result = tool.steps.length
                  ? summarizeToolSteps(tool.steps)
                  : tool.key === 'MAP'
                    ? '独立支路 · 不参与本次主链计算'
                    : terminal ? '本次作业未产生执行结果' : '等待工具返回结果';
                const detail = tool.steps.length
                  ? tool.steps.map((step) => `[${step.name}]\n${String(step.detail || '暂无输出')}`).join('\n\n')
                  : tool.key === 'MAP'
                    ? 'MAP 是独立三维气动支路，与本次主链作业无数据依赖，需通过独立接口提交计算。\n本次主链作业未执行 MAP。'
                    : '本次作业暂未产生该工具的输出。';
                return (
                  <div className={`phase2-tool ${tool.status}`} key={tool.key}>
                    <button
                      type="button"
                      className="phase2-tool-head"
                      aria-expanded={openTool === tool.key}
                      title="点击展开或收起该工具的完整输出"
                      onClick={() => setOpenTool(openTool === tool.key ? null : tool.key)}
                    >
                      <span className="phase2-tool-icon">
                        {tool.status === 'succeeded' || tool.status === 'skipped'
                          ? <IconCheckCircle />
                          : tool.status === 'failed'
                            ? <IconCloseCircle />
                            : tool.status === 'running'
                              ? <span className="pulse-dot" />
                              : <IconClockCircle />}
                      </span>
                      <span className="phase2-tool-title"><strong>{tool.label}</strong><span>{tool.description}</span></span>
                      <span className="phase2-tool-status">{tool.status === 'succeeded' ? '成功' : tool.status === 'failed' ? '失败' : tool.status === 'skipped' ? '跳过' : tool.status === 'running' ? '执行中' : '待执行'}</span>
                      <span className="phase2-tool-time">{tool.finishedAt ? formatTime(tool.finishedAt) : '—'}</span>
                      <span className="phase2-tool-duration">{tool.duration == null ? '—' : `${tool.duration.toFixed(2)} s`}</span>
                    </button>
                    <div className="phase2-tool-result">
                      <span className="phase2-tool-result-label">结果</span>
                      <span>{result}</span>
                    </div>
                    <div className="phase2-tool-environment" title={missingAssets?.join('\n')}>{environment}</div>
                    {openTool === tool.key && (
                      <>
                        <div className="phase2-tool-meta">
                          <span>执行记录：{tool.steps.length} 项</span>
                          <span>完成时间：{tool.finishedAt ? formatTime(tool.finishedAt) : '—'}</span>
                          <span>累计耗时：{tool.duration == null ? '—' : `${tool.duration.toFixed(2)} s`}</span>
                        </div>
                        <pre className="phase2-tool-detail">{detail}</pre>
                      </>
                    )}
                  </div>
                );
              })}
            </div>
            <div className="tool-actions">
              {report && <Button onClick={() => setShowReport((value) => !value)}>{showReport ? '收起分析报告' : '展开分析报告'}</Button>}
              {report && job?.status === 'succeeded' && (
                <>
                  <Button loading={exporting === 'html'} onClick={() => void exportReportHtml()}>导出 HTML</Button>
                  <Button loading={exporting === 'pdf'} onClick={() => void exportReportPdf()}>导出 PDF</Button>
                </>
              )}
              <span className="run-id">作业 ID：{jobId}</span>
            </div>
            {showReport && report && (
              <div className="phase2-report-shell">
                <div className="phase2-report-head">
                  <div className="phase2-report-head-title"><strong>二阶段分析报告</strong><span>Plots · {jobId}</span></div>
                  <div className="phase2-report-head-actions">
                    <Button size="mini" loading={exporting === 'html'} onClick={() => void exportReportHtml()}>导出 HTML</Button>
                    <Button size="mini" loading={exporting === 'pdf'} onClick={() => void exportReportPdf()}>导出 PDF</Button>
                    <Button
                      size="mini"
                      type="text"
                      disabled={!reportHtml}
                      onClick={() => {
                        if (!reportHtml) return;
                        const url = URL.createObjectURL(new Blob([reportHtml], { type: 'text/html;charset=utf-8' }));
                        window.open(url, '_blank', 'noopener');
                        window.setTimeout(() => URL.revokeObjectURL(url), 60000);
                      }}
                    >
                      新窗口打开
                    </Button>
                  </div>
                </div>
                {reportLoading && <div className="phase2-report-loading"><Spin size={18} /> 正在加载分析报告…</div>}
                <iframe
                  className="phase2-report-frame"
                  srcDoc={reportHtml ?? ''}
                  title={`二阶段分析报告 ${jobId}`}
                />
              </div>
            )}
          </div>
        </div>
      </div>
      <Modal
        title={`导出 PDF（备用打印方案）· 二阶段分析报告 ${jobId}`}
        visible={pdfVisible}
        onCancel={() => setPdfVisible(false)}
        footer={<>
          <span className="pdf-preview-hint">直接导出不可用时使用：在打印对话框中选择“另存为 PDF”即可保存</span>
          <Button onClick={() => setPdfVisible(false)}>取消</Button>
          <Button type="primary" onClick={printPdfPreview}>打印 / 另存为 PDF</Button>
        </>}
        style={{ width: 1120, maxWidth: '94vw' }}
        unmountOnExit
      >
        {pdfHtml ? (
          <iframe
            ref={pdfFrameRef}
            className="phase2-pdf-frame"
            srcDoc={pdfHtml}
            title={`PDF 打印预览 ${jobId}`}
          />
        ) : (
          <div className="phase2-report-loading"><Spin size={18} /> 正在生成打印文档…</div>
        )}
      </Modal>
    </div>
  );
}

function DesignRunCard({
  runId,
  task,
  data,
  timestamp,
  api,
  onStop,
  onResume,
  onRefresh,
}: {
  runId: string;
  task?: Task;
  data?: RunData;
  timestamp?: string;
  api: ThnlApi;
  onStop: () => void;
  onResume: () => void;
  onRefresh: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [showFull, setShowFull] = useState(false);
  const progress = data?.progress;
  const status = progress?.status || task?.status;
  const statusInfo = statusMeta(status);
  const counts = progress?.counts ?? {};
  const estimatedProgress = status === 'completed'
    ? 100
    : progress?.progress_percent ?? Math.min(96, Math.max(6, ((counts.evaluated_round_count ?? 0) * 10) + 12));

  return (
    <div className="message-row assistant-message">
      <div className="message-avatar robot"><IconRobot /></div>
      <div className="message-stack">
        {(timestamp || task?.created_at) && <small className="message-time">{formatTime(timestamp || task?.created_at)}</small>}
        <div className="message-bubble">
          <div className="message-actions"><Tooltip content="复制"><Button aria-label="复制消息" size="mini" shape="circle" icon={<IconCopy />} onClick={() => void copyMessage(status === 'completed' ? 'THNL 一维方案优化已完成' : status === 'failed' ? 'THNL 一维方案优化任务执行失败' : 'THNL 一维方案优化正在执行')} /></Tooltip></div>
          <div className="message-author">WuShi <span>正在使用 THNL</span></div>
        {status === 'completed'
          ? <CompletedRunSummary data={data?.result} counts={counts} />
          : <p>{status === 'failed' ? '任务执行失败，请查看错误信息后恢复任务。' : '已理解设计目标，正在调用一维方案优化工具执行参数推荐、软件评估和迭代优化。'}</p>}

        <div className={`tool-card ${status === 'failed' ? 'tool-failed' : ''} ${status === 'completed' && !expanded ? 'tool-compact' : ''}`}>
          <div className="tool-card-header">
            <div className="tool-logo"><IconCode /></div>
            <div className="tool-title"><strong>THNL · 一维方案优化</strong><span>专业工具 · 1D_Design.exe</span></div>
            <Tag color={statusInfo.color}>{statusInfo.label}</Tag>
          </div>
          {(status !== 'completed' || expanded) && <div className="tool-progress">
            <div className="progress-copy"><span>总体进度</span><strong>{estimatedProgress}%</strong></div>
            <ArcoProgress percent={estimatedProgress} showText={false} color={status === 'failed' ? '#e5484d' : '#2f62d5'} />
          </div>}
          {(status !== 'completed' || expanded) && <ToolTimeline progress={progress} />}
          <div className="tool-stats">
            <div><span>优化轮次</span><strong>{progress?.round_index ?? 0}</strong></div>
            <div><span>候选批次</span><strong>{counts.proposal_count ?? 0}</strong></div>
            <div><span>累计评估点</span><strong>{counts.evaluation_point_count ?? counts.result_row_count ?? 0}</strong></div>
            <div><span>累计可行方案</span><strong>{counts.feasible_result_count ?? 0}</strong></div>
          </div>
          {status === 'completed' && (
            <div className="inline-result-toggle">
              <Button onClick={() => setShowFull((value) => !value)}>{showFull ? '收起完整结果' : '展开完整结果'}</Button>
            </div>
          )}
          {status === 'completed' && showFull && (
            <div className="inline-tool-results">
              <RecommendedSolution data={data?.result} />
              <EvaluationPanel data={data?.evaluations} rules={data?.spec?.objective?.rules} />
              <VisualizationPanel data={data?.evaluations} rules={data?.spec?.objective?.rules} result={data?.result} />
              <FileList files={data?.files} runId={runId} api={api} inline />
            </div>
          )}
          {(task?.error || progress?.error) && <div className="tool-error"><IconCloseCircle />{task?.error || progress?.error}</div>}
          <div className="tool-actions">
            {status === 'running' && <Button icon={<IconPause />} onClick={onStop}>停止任务</Button>}
            {(status === 'stopped' || status === 'failed') && <Button type="primary" icon={<IconPlayArrow />} onClick={onResume}>恢复任务</Button>}
            {status === 'completed' ? <Button onClick={() => setExpanded((value) => !value)}>{expanded ? '收起过程' : '查看过程'}</Button> : <Button icon={<IconRefresh />} onClick={onRefresh}>刷新结果</Button>}
            <span className="run-id">运行 ID：{runId}</span>
        </div>
      </div>
        </div>
      </div>
    </div>
  );
}

function GeneralConversation({
  messages,
  tasks,
  runData,
  api,
  onStopTask,
  onResumeTask,
  onRefreshRun,
  onDeleteExchange,
}: {
  messages: ChatMessage[];
  tasks: Task[];
  runData: Record<string, RunData>;
  api: ThnlApi;
  onStopTask: (runId: string) => void;
  onResumeTask: (runId: string) => void;
  onRefreshRun: (runId: string) => void;
  onDeleteExchange: (messageId: string) => void;
}) {
  return (
    <div className="message-stream">
      {messages.map((message, index) => {
        if (message.role === 'assistant' && message.kind === 'phase2' && message.job_id) {
          return (
            <ToolResultBoundary key={`${index}-${message.job_id}`}>
              <Phase2RunCard
                jobId={message.job_id}
                runId={message.run_id}
                timestamp={message.timestamp}
                api={api}
              />
            </ToolResultBoundary>
          );
        }
        if (message.role === 'assistant' && message.kind === 'task' && message.run_id) {
          return (
            <ToolResultBoundary key={`${index}-${message.run_id}`}>
              <DesignRunCard
                runId={message.run_id}
                task={tasks.find((task) => task.run_id === message.run_id)}
                data={runData[message.run_id]}
                timestamp={message.timestamp}
                api={api}
                onStop={() => onStopTask(message.run_id!)}
                onResume={() => onResumeTask(message.run_id!)}
                onRefresh={() => onRefreshRun(message.run_id!)}
              />
            </ToolResultBoundary>
          );
        }
        const citationTargets = new Map<string, { label: number; target: string }>();
        (message.sources ?? []).forEach((source, sourceIndex) => {
          if (source.citation_id && !citationTargets.has(source.citation_id)) {
            citationTargets.set(source.citation_id, {
              label: sourceIndex + 1,
              target: `knowledge-source-${index}-${sourceIndex}`,
            });
          }
        });
        const renderedContent = message.content.replace(/\[(cite_[A-Za-z0-9_-]+)\]/g, (citation, citationId: string) => {
          const source = citationTargets.get(citationId);
          return source ? `[${source.label}](#${source.target})` : citation;
        });
        return (
          <div className={`message-row ${message.role === 'user' ? 'user-message' : 'assistant-message'}`} key={`${index}-${message.role}`}>
            {message.role === 'assistant' && <div className="message-avatar robot"><IconRobot /></div>}
            <div className="message-stack">
              {message.timestamp && <small className="message-time">{formatTime(message.timestamp)}</small>}
              <div className="message-bubble">
                <div className="message-actions">
                  <Tooltip content="复制"><Button aria-label="复制消息" size="mini" shape="circle" icon={<IconCopy />} onClick={() => void copyMessage(message.content)} /></Tooltip>
                  {message.role === 'user' && message.message_id && <Tooltip content="删除本轮对话"><Button aria-label="删除本轮对话" size="mini" shape="circle" status="danger" icon={<IconDelete />} onClick={() => onDeleteExchange(message.message_id!)} /></Tooltip>}
                </div>
                {message.role !== 'user' && (
                  <div className="message-author">
                    WuShi
                    {message.mode === 'unsupported_professional_tool'
                      ? <span>能力说明</span>
                      : message.mode === 'knowledge_qa' ? <span>正在检索知识库</span> : null}
                  </div>
                )}
                <div className="chat-answer">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{renderedContent}</ReactMarkdown>
                </div>
                {message.sources && message.sources.length > 0 && (
                  <div className="message-sources">
                    <strong>参考来源</strong>
                    {(message.sources ?? []).map((source, sourceIndex) => (
                      <details className="message-source" id={`knowledge-source-${index}-${sourceIndex}`} key={`${source.citation_id || source.title || source.source || 'source'}-${sourceIndex}`}>
                        <summary><span className="source-number">[{sourceIndex + 1}]</span>{[source.book_title, source.chapter, source.page ? `第${source.page}页` : '', source.relevance != null ? `相关度 ${source.relevance}` : ''].filter(Boolean).join(' · ') || source.title || source.source}</summary>
                        {(source.snippet || source.content) && <p>{source.snippet || source.content}</p>}
                      </details>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default function App() {
  const [baseUrl, setBaseUrl] = useState(() => localStorage.getItem('thnl-api-url') || DEFAULT_API_URL);
  const [draftBaseUrl, setDraftBaseUrl] = useState(baseUrl);
  const [knowledgeAdminToken, setKnowledgeAdminToken] = useState(() => localStorage.getItem('thnl-knowledge-admin-token') || '');
  const api = useMemo(() => new ThnlApi(baseUrl.replace(/\/$/, '')), [baseUrl]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [runData, setRunData] = useState<Record<string, RunData>>({});
  const [prompt, setPrompt] = useState('');
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [search, setSearch] = useState('');
  const [loadingTasks, setLoadingTasks] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [capturing, setCapturing] = useState(false);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [retrievalMode, setRetrievalMode] = useState<RetrievalMode>('auto');
  const [knowledgeOpen, setKnowledgeOpen] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [renameTarget, setRenameTarget] = useState<ChatSummary | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [modelSettings, setModelSettings] = useState<ModelSettings>(DEFAULT_MODEL_SETTINGS);
  const [modelApiKey, setModelApiKey] = useState('');
  const [settingsLoading, setSettingsLoading] = useState(false);
  const [settingsSaving, setSettingsSaving] = useState(false);
  const [defaultRestoring, setDefaultRestoring] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState(235);
  const [artifactOpen, setArtifactOpen] = useState(false);
  const [artifactWidth, setArtifactWidth] = useState(370);
  const [error, setError] = useState<string | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [knowledgeStatus, setKnowledgeStatus] = useState<{ configured: boolean; provider: string; endpoint?: string | null } | null>(null);
  const didRestoreRef = useRef(false);
  const requestedRunIdsRef = useRef(new Set<string>());
  const loadTasks = useCallback(async (selectFirst = false) => {
    try {
      const list = await api.listTasks();
      list.sort((a, b) => b.created_at.localeCompare(a.created_at));
      setTasks(list);
      setError(null);
      if (selectFirst && list.length) setSelectedId(list[0].run_id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setLoadingTasks(false);
    }
  }, [api]);

  const loadChats = useCallback(async () => {
    try {
      setChats(await api.listChats());
    } catch {
      setChats([]);
    }
  }, [api]);

  const loadHealth = useCallback(async () => {
    try {
      const [next, knowledge] = await Promise.all([api.health(), api.knowledgeStatus()]);
      setHealth(next);
      setKnowledgeStatus(knowledge);
    } catch {
      setHealth(null);
      setKnowledgeStatus(null);
    }
  }, [api]);

  const openSettings = useCallback(async () => {
    setDraftBaseUrl(baseUrl);
    setModelApiKey('');
    setSettingsOpen(true);
    setSettingsLoading(true);
    try {
      setModelSettings(await api.modelSettings());
    } catch (cause) {
      Message.warning(`模型配置读取失败：${cause instanceof Error ? cause.message : String(cause)}`);
    } finally {
      setSettingsLoading(false);
    }
  }, [api, baseUrl]);

  async function restoreDefaultModel() {
    if (!window.confirm('恢复最开始的模型地址、模型名称和 API Key？')) return;
    setDefaultRestoring(true);
    try {
      const restored = await api.restoreDefaultModelSettings();
      setModelSettings(restored);
      setModelApiKey('');
      await loadHealth();
      Message.success('已恢复最开始的默认模型配置');
    } catch (cause) {
      Message.error(`默认配置恢复失败：${cause instanceof Error ? cause.message : String(cause)}`);
    } finally {
      setDefaultRestoring(false);
    }
  }

  const selectChat = useCallback(async (chatId: string) => {
    try {
      const record = await api.getChat(chatId);
      const latestRun = latestRunId(record.messages);
      setActiveChatId(record.chat_id);
      setKnowledgeOpen(false);
      setChatMessages(record.messages);
      setSelectedId(latestRun);
      setArtifactOpen(Boolean(latestRun) && !window.matchMedia('(max-width: 940px)').matches);
      rememberLastOpen(record.chat_id);
      setSidebarOpen(false);
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    }
  }, [api]);

  const selectTask = useCallback(async (runId: string) => {
    try {
      const record = await api.ensureTaskChat(runId);
      setActiveChatId(record.chat_id);
      setKnowledgeOpen(false);
      setChatMessages(record.messages);
      setSelectedId(runId);
      setArtifactOpen(!window.matchMedia('(max-width: 940px)').matches);
      rememberLastOpen(record.chat_id);
      setSidebarOpen(false);
      void loadChats();
    } catch {
      setSelectedId(runId);
      setArtifactOpen(!window.matchMedia('(max-width: 940px)').matches);
      setActiveChatId(null);
      setChatMessages([]);
      rememberLastOpen(runId);
      setSidebarOpen(false);
    }
  }, [api, loadChats]);

  async function submitRename() {
    const title = renameValue.trim();
    if (!renameTarget || !title) return;
    try {
      await api.renameChat(renameTarget.chat_id, title);
      setRenameTarget(null);
      await loadChats();
      Message.success('对话已重命名');
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    }
  }

  async function deleteChatRecord(chatId: string) {
    if (!window.confirm('确定删除这条历史对话吗？此操作不可恢复。')) return;
    try {
      await api.deleteChat(chatId);
      if (activeChatId === chatId) {
        setActiveChatId(null);
        setSelectedId(null);
        setChatMessages([]);
        rememberLastOpen(null);
      }
      await loadChats();
      Message.success('对话已删除');
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    }
  }

  async function deleteTaskRecord(runId: string) {
    if (!window.confirm('确定删除这个设计任务吗？任务工作区文件也会一并删除，且不可恢复。')) return;
    try {
      await api.deleteTask(runId);
      if (selectedId === runId) {
        setSelectedId(null);
        setActiveChatId(null);
        setChatMessages([]);
        rememberLastOpen(null);
      }
      await loadTasks(false);
      await loadChats();
      Message.success('设计任务已删除');
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    }
  }

  async function deleteExchange(messageId: string) {
    if (!activeChatId || !window.confirm('确定删除这条问题及其对应的助手回答吗？')) return;
    try {
      const record = await api.deleteChatExchange(activeChatId, messageId);
      setChatMessages(record.messages);
      setSelectedId(latestRunId(record.messages));
      await loadChats();
      Message.success('本轮对话已删除');
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    }
  }

  const refreshRun = useCallback(async (runId: string, quiet = false) => {
    if (!quiet) setRefreshing(true);
    const calls = await Promise.allSettled([
      api.progress(runId),
      api.taskSpec(runId),
      api.proposals(runId),
      api.candidatePoints(runId),
      api.evaluations(runId),
      api.result(runId),
      api.files(runId),
      api.belief(runId),
    ]);
    const [progress, spec, proposals, candidatePoints, evaluations, result, files, belief] = calls;
    setRunData((previous) => ({
      ...previous,
      [runId]: {
        ...previous[runId],
        ...(progress.status === 'fulfilled' ? { progress: progress.value } : {}),
        ...(spec.status === 'fulfilled' ? { spec: spec.value } : {}),
        ...(proposals.status === 'fulfilled' ? { proposals: proposals.value } : {}),
        ...(candidatePoints.status === 'fulfilled' ? { candidatePoints: candidatePoints.value } : {}),
        ...(evaluations.status === 'fulfilled' ? { evaluations: evaluations.value } : {}),
        ...(result.status === 'fulfilled' ? { result: result.value } : {}),
        ...(files.status === 'fulfilled' ? { files: files.value } : {}),
        ...(belief.status === 'fulfilled' ? { belief: belief.value } : {}),
      },
    }));
    if (progress.status === 'rejected') setError(progress.reason instanceof Error ? progress.reason.message : String(progress.reason));
    else setError(null);
    if (!quiet) setRefreshing(false);
  }, [api]);

  useEffect(() => { void loadTasks(false); void loadChats(); void loadHealth(); }, [loadTasks, loadChats, loadHealth]);
  useEffect(() => {
    const media = window.matchMedia('(max-width: 940px)');
    const handle = (event: MediaQueryListEvent | MediaQueryList) => { if (event.matches) setArtifactOpen(false); };
    handle(media);
    media.addEventListener('change', handle);
    return () => media.removeEventListener('change', handle);
  }, []);
  useEffect(() => {
    if (!selectedId || knowledgeOpen) return;
    void refreshRun(selectedId);
    const timer = window.setInterval(() => void refreshRun(selectedId, true), 2500);
    return () => window.clearInterval(timer);
  }, [selectedId, knowledgeOpen, refreshRun]);
  useEffect(() => {
    const runIds = [...new Set(chatMessages.map((message) => message.run_id).filter((runId): runId is string => Boolean(runId)))];
    runIds.forEach((runId) => {
      if (runId === selectedId || runData[runId] || requestedRunIdsRef.current.has(runId)) return;
      requestedRunIdsRef.current.add(runId);
      void refreshRun(runId, true);
    });
  }, [chatMessages, selectedId, runData, refreshRun]);
  useEffect(() => {
    const timer = window.setInterval(() => { void loadTasks(false); void loadHealth(); }, 10000);
    return () => window.clearInterval(timer);
  }, [loadTasks, loadHealth]);
  useEffect(() => {
    if (didRestoreRef.current || loadingTasks || (!tasks.length && !chats.length)) return;
    didRestoreRef.current = true;
    const lastOpen = readLastOpen();
    const lastChat = lastOpen?.startsWith('chat_') ? chats.find((chat) => chat.chat_id === lastOpen) : null;
    if (lastChat) {
      void selectChat(lastChat.chat_id);
      return;
    }
    const lastTask = lastOpen ? tasks.find((task) => task.run_id === lastOpen) : null;
    if (lastTask) {
      void selectTask(lastTask.run_id);
      return;
    }
    if (chats.length) {
      void selectChat(chats[0].chat_id);
      return;
    }
    if (tasks.length) {
      void selectTask(tasks[0].run_id);
    }
  }, [tasks, chats, loadingTasks, selectChat, selectTask]);
  const selectedTask = tasks.find((task) => task.run_id === selectedId);
  const current = selectedId ? runData[selectedId] ?? {} : {};
  const progress = current.progress;
  const status = progress?.status || selectedTask?.status;
  const statusInfo = statusMeta(status);
  const counts = progress?.counts ?? {};

  const unifiedItems = useMemo(() => {
    const chatItems = chats.map((chat) => ({
      kind: 'chat' as const,
      id: chat.chat_id,
      title: chat.title,
      updated: chat.updated_at,
    }));
    const chatRunIds = new Set(chats.flatMap((chat) => chat.run_ids ?? []));
    const taskItems = tasks.filter((task) => !chatRunIds.has(task.run_id)).map((task) => ({
      kind: 'task' as const,
      id: task.run_id,
      title: compactRunName(task.run_id),
      updated: task.created_at,
      task,
    }));
    return [...chatItems, ...taskItems].sort((a, b) => b.updated.localeCompare(a.updated));
  }, [chats, tasks]);

  const filteredItems = unifiedItems.filter((item) =>
    `${item.title} ${item.id}`.toLowerCase().includes(search.toLowerCase()),
  );

  async function submitTask() {
    const clean = prompt.trim();
    if (!clean) return;
    setSubmitting(true);
    try {
      let chatId = activeChatId;
      let history = chatMessages;
      if (!chatId && selectedId) {
        const ensured = await api.ensureTaskChat(selectedId);
        chatId = ensured.chat_id;
        history = ensured.messages;
        setActiveChatId(chatId);
        setChatMessages(history);
        await loadChats();
      }
      const routed = await api.assistantRespond(clean, history, chatId, attachments, retrievalMode);
      chatId = routed.chat_id || chatId;
      const timestamp = new Date().toISOString();
      const nextMessages: ChatMessage[] = [
        ...history,
        { role: 'user', content: clean, timestamp },
        { role: 'assistant', content: routed.answer, mode: routed.mode, sources: routed.sources, skill: routed.skill || undefined, timestamp },
      ];
      setChatMessages(nextMessages);
      setPrompt('');
      setAttachments([]);
      setActiveChatId(chatId);
      rememberLastOpen(chatId);
      await loadChats();
      if (chatId) {
        const persisted = await api.getChat(chatId);
        setChatMessages(persisted.messages);
      }
      if (routed.mode !== 'turbine_design') {
        setSelectedId(latestRunId(history));
        return;
      }
      if (health && health.status !== 'ok') {
        Message.warning('已识别为涡轮设计任务，但运行环境尚未就绪，请先检查 Docker、模型配置和 Evaluator。');
        return;
      }
      const taskNeedsKnowledge = retrievalMode === 'knowledge' || (retrievalMode === 'auto' && /知识库|书籍|文献|规范|资料/.test(clean));
      const created = await api.createTask(clean, taskNeedsKnowledge ? { query: clean, top_k: 6 } : undefined, attachments, chatId);
      if (chatId) {
        const record = await api.getChat(chatId);
        setChatMessages(record.messages);
        setActiveChatId(record.chat_id);
      }
      setSelectedId(created.run_id);
      await loadChats();
      await loadTasks(false);
      Message.success('一维方案优化任务已启动');
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSubmitting(false);
    }
  }

  async function captureArtifact() {
    const target = document.querySelector<HTMLElement>('.artifact-panel');
    if (!target) {
      Message.error('当前没有可截图的设计成果区域');
      return;
    }
    setCapturing(true);
    let captureTarget: HTMLElement | null = null;
    try {
      captureTarget = target.cloneNode(true) as HTMLElement;
      captureTarget.querySelector('.artifact-resize-handle')?.remove();
      captureTarget.querySelectorAll('.arco-tabs-content-item:not(.arco-tabs-content-item-active)').forEach((item) => item.remove());

      Object.assign(captureTarget.style, {
        position: 'fixed',
        left: '-100000px',
        top: '0',
        width: `${target.clientWidth}px`,
        height: 'auto',
        minHeight: '0',
        overflow: 'visible',
        visibility: 'visible',
        transform: 'none',
        background: '#ffffff',
      });
      captureTarget.querySelectorAll<HTMLElement>([
        '.artifact-tabs',
        '.arco-tabs-content',
        '.arco-tabs-content-inner',
        '.arco-tabs-content-item',
        '.arco-tabs-pane',
        '.panel-scroll',
      ].join(',')).forEach((element) => {
        element.style.width = '100%';
        element.style.height = 'auto';
        element.style.minHeight = '0';
        element.style.maxHeight = 'none';
        element.style.overflow = 'visible';
        element.style.transform = 'none';
        element.style.marginLeft = '0';
        element.style.marginRight = '0';
      });
      const sourceCanvases = target.querySelectorAll<HTMLCanvasElement>('.arco-tabs-content-item-active canvas');
      const clonedCanvases = captureTarget.querySelectorAll<HTMLCanvasElement>('.arco-tabs-content-item-active canvas');
      sourceCanvases.forEach((sourceCanvas, index) => {
        const clonedCanvas = clonedCanvases[index];
        if (!clonedCanvas) return;
        clonedCanvas.width = sourceCanvas.width;
        clonedCanvas.height = sourceCanvas.height;
        clonedCanvas.getContext('2d')?.drawImage(sourceCanvas, 0, 0);
      });
      document.body.appendChild(captureTarget);
      await document.fonts.ready;
      await new Promise<void>((resolve) => window.requestAnimationFrame(() => resolve()));

      const { default: html2canvas } = await import('html2canvas');
      const contentWidth = Math.ceil(captureTarget.scrollWidth);
      const contentHeight = Math.ceil(captureTarget.scrollHeight);
      const scale = Math.max(0.1, Math.min(2, 30000 / Math.max(contentWidth, contentHeight)));
      const canvas = await html2canvas(captureTarget, {
        backgroundColor: '#ffffff',
        scale,
        useCORS: true,
        logging: false,
        width: contentWidth,
        height: contentHeight,
        windowWidth: contentWidth,
        windowHeight: contentHeight,
      });
      const timestamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-');
      const activeTab = target.querySelector<HTMLElement>('.arco-tabs-header-title-active')?.innerText.trim() || '成果';
      const link = document.createElement('a');
      link.href = canvas.toDataURL('image/png');
      link.download = `${selectedId || 'tool-result'}-${activeTab}-${timestamp}.png`;
      link.click();
      Message.success(`已导出“${activeTab}”完整长图`);
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    } finally {
      captureTarget?.remove();
      setCapturing(false);
    }
  }

  function startArtifactResize(event: ReactPointerEvent<HTMLDivElement>) {
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = artifactWidth;
    const move = (moveEvent: PointerEvent) => setArtifactWidth(Math.min(520, Math.max(340, startWidth + startX - moveEvent.clientX)));
    const stop = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', stop); };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', stop);
  }

  function startSidebarResize(event: ReactPointerEvent<HTMLDivElement>) {
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = sidebarWidth;
    const move = (moveEvent: PointerEvent) => setSidebarWidth(Math.min(420, Math.max(190, startWidth + moveEvent.clientX - startX)));
    const stop = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', stop); };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', stop);
  }

  async function addFiles(fileList: FileList | File[]) {
    const incoming = Array.from(fileList);
    if (!incoming.length) return;
    const parsed = await Promise.all(incoming.map((file) => readAttachmentFile(file)));
    setAttachments((previous) => [...previous, ...parsed].slice(0, 10));
  }

  function removeAttachment(index: number) {
    setAttachments((previous) => previous.filter((_, itemIndex) => itemIndex !== index));
  }

  useEffect(() => {
    let depth = 0;
    function hasFiles(event: DragEvent) {
      return Array.from(event.dataTransfer?.types ?? []).includes('Files');
    }
    function onDragEnter(event: DragEvent) {
      if (!hasFiles(event)) return;
      event.preventDefault();
      depth += 1;
      setDragActive(true);
    }
    function onDragOver(event: DragEvent) {
      if (!hasFiles(event)) return;
      event.preventDefault();
    }
    function onDragLeave(event: DragEvent) {
      if (!hasFiles(event)) return;
      depth = Math.max(0, depth - 1);
      if (depth === 0) setDragActive(false);
    }
    function onDrop(event: DragEvent) {
      if (!hasFiles(event)) return;
      event.preventDefault();
      depth = 0;
      setDragActive(false);
      if (event.dataTransfer?.files?.length) void addFiles(event.dataTransfer.files);
    }
    window.addEventListener('dragenter', onDragEnter);
    window.addEventListener('dragover', onDragOver);
    window.addEventListener('dragleave', onDragLeave);
    window.addEventListener('drop', onDrop);
    return () => {
      window.removeEventListener('dragenter', onDragEnter);
      window.removeEventListener('dragover', onDragOver);
      window.removeEventListener('dragleave', onDragLeave);
      window.removeEventListener('drop', onDrop);
    };
  }, []);

  async function stopTaskRun(runId: string | null) {
    if (!runId) return;
    try {
      await api.stop(runId);
      await Promise.all([refreshRun(runId), loadTasks(false)]);
      Message.success('任务已停止');
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    }
  }

  async function resumeTaskRun(runId: string | null) {
    if (!runId) return;
    try {
      await api.resume(runId);
      await Promise.all([refreshRun(runId), loadTasks(false)]);
      Message.success('任务已恢复');
    } catch (cause) {
      Message.error(cause instanceof Error ? cause.message : String(cause));
    }
  }

  async function saveSettings() {
    const clean = draftBaseUrl.trim().replace(/\/$/, '');
    if (!clean) return;
    if (!modelSettings.model.trim() || !modelSettings.base_url.trim()) {
      Message.warning('请填写模型名称和 Base URL');
      return;
    }
    setSettingsSaving(true);
    try {
      const targetApi = new ThnlApi(clean);
      await targetApi.updateModelSettings({
        model_type: modelSettings.model_type,
        vendor: modelSettings.vendor,
        model: modelSettings.model.trim(),
        base_url: modelSettings.base_url.trim(),
        temperature: modelSettings.temperature,
        ...(modelApiKey.trim() ? { api_key: modelApiKey.trim() } : {}),
      });
    } catch (cause) {
      Message.error(`设置保存失败：${cause instanceof Error ? cause.message : String(cause)}`);
      setSettingsSaving(false);
      return;
    }
    localStorage.setItem('thnl-api-url', clean);
    if (knowledgeAdminToken.trim()) localStorage.setItem('thnl-knowledge-admin-token', knowledgeAdminToken.trim());
    else localStorage.removeItem('thnl-knowledge-admin-token');
    setBaseUrl(clean);
    setSelectedId(null);
    setActiveChatId(null);
    setChatMessages([]);
    setTasks([]);
    setChats([]);
    setRunData({});
    setHealth(null);
    setKnowledgeStatus(null);
    setLoadingTasks(true);
    didRestoreRef.current = false;
    setSettingsOpen(false);
    setSettingsSaving(false);
    Message.success('服务和模型设置已保存');
  }

  return (
    <div className={`app-shell ${sidebarCollapsed ? 'sidebar-collapsed' : ''} ${artifactOpen ? '' : 'artifact-collapsed'}`} style={{ '--sidebar-width': `${sidebarWidth}px`, '--artifact-width': `${artifactWidth}px` } as CSSProperties}>
      <aside className={`sidebar ${sidebarOpen ? 'mobile-open' : ''}`}>
        <div className="sidebar-resize-handle" role="separator" aria-label="调整左侧栏宽度" aria-orientation="vertical" onPointerDown={startSidebarResize} />
        <div className="brand">
          <div className="brand-mark"><span /><span /><span /></div>
          <div className="brand-copy"><strong>悟实 · 工程设计</strong><small>航发涡轮叶片智能设计平台</small></div>
          <button className="panel-collapse-button" type="button" title={sidebarCollapsed ? '展开左栏' : '收起左栏'} onClick={() => setSidebarCollapsed((value) => !value)}><IconApps /></button>
        </div>

        <Button type="primary" long icon={<IconPlus />} className="new-task" onClick={() => { setKnowledgeOpen(false); setSelectedId(null); setActiveChatId(null); setChatMessages([]); setPrompt(''); setArtifactOpen(false); rememberLastOpen(null); setSidebarOpen(false); }}>
          新建对话或设计任务
        </Button>

        <button className="knowledge-nav phase2-nav" type="button" onClick={() => { window.location.href = '/phase2.html'; }}><span className="task-icon"><IconThunderbolt /></span><span><strong>二阶段分析</strong><small>高保真链式校核与报告</small></span></button>

        <button className="knowledge-nav governance-nav" type="button" onClick={() => { window.location.href = '/governance.html'; }}><span className="task-icon"><IconSettings /></span><span><strong>治理面</strong><small>槽位版本、补丁与审计</small></span></button>

        <button className={`knowledge-nav ${knowledgeOpen ? 'active' : ''}`} type="button" onClick={() => { setKnowledgeOpen(true); setArtifactOpen(false); setSidebarOpen(false); }}><span className="task-icon"><IconFolder /></span><span><strong>知识库</strong><small>文档、索引与检索测试</small></span></button>

        <div className="search-box"><IconSearch /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜索会话" /></div>
        <div className="sidebar-section-title"><span>会话</span><span>{unifiedItems.length}</span></div>

        <div className="task-list">
          {loadingTasks ? <Spin className="sidebar-spinner" /> : filteredItems.length ? filteredItems.map((item) => {
            const isActive = item.kind === 'chat'
              ? activeChatId === item.id
              : activeChatId === null && selectedId === item.id;
            if (item.kind === 'chat') {
              return (
                <div className={`task-item chat-item ${isActive ? 'active' : ''}`} key={`chat-${item.id}`}>
                  <button className="task-item-main" type="button" onClick={() => void selectChat(item.id)}>
                    <span className="task-copy"><strong>{item.title}</strong><small>{formatTime(item.updated)}</small></span>
                  </button>
                  <span className="task-item-actions">
                    <button type="button" aria-label="重命名" title="重命名" onClick={() => { setRenameTarget({ chat_id: item.id, title: item.title, created_at: '', updated_at: item.updated }); setRenameValue(item.title); }}>
                      <IconEdit />
                    </button>
                    <button type="button" aria-label="删除" title="删除" onClick={() => void deleteChatRecord(item.id)}>
                      <IconDelete />
                    </button>
                  </span>
                </div>
              );
            }
            const task = item.task;
            const meta = statusMeta(runData[task.run_id]?.progress?.status || task.status);
            return (
              <div className={`task-item chat-item ${isActive ? 'active' : ''}`} key={`task-${task.run_id}`}>
                <button className="task-item-main" type="button" onClick={() => void selectTask(task.run_id)}>
                  <span className="task-copy"><strong>{item.title}</strong><small>{formatTime(item.updated)}</small></span>
                  <Badge status={task.status === 'failed' ? 'error' : task.status === 'completed' ? 'success' : task.status === 'running' ? 'processing' : 'default'} text={meta.label} />
                </button>
                <span className="task-item-actions">
                  <button type="button" aria-label="删除任务" title="删除任务" onClick={() => void deleteTaskRecord(task.run_id)}>
                    <IconDelete />
                  </button>
                </span>
              </div>
            );
          }) : <div className="sidebar-empty">还没有会话</div>}
        </div>

        <div className="sidebar-footer">
          <button onClick={() => void openSettings()}><IconSettings /><span>服务设置</span></button>
          <div className="service-state"><span className={error || !health ? 'offline' : health.status === 'ok' ? 'online' : 'warning'} />{error || !health ? '服务未连接' : health.status === 'ok' ? '运行环境已就绪' : '部分服务未就绪'}</div>
        </div>
      </aside>

      <main className="workspace">
        <header className="workspace-header">
          <button className="mobile-menu" onClick={() => setSidebarOpen((value) => !value)}><IconApps /></button>
          <div>
            <div className="eyebrow">智能设计工作台</div>
            <h1>{knowledgeOpen ? '知识库管理' : activeChatId ? chats.find((item) => item.chat_id === activeChatId)?.title || 'WuShi 对话' : selectedId ? compactRunName(selectedId) : '新建问题或设计任务'}</h1>
          </div>
          <div className="header-actions">
            {!knowledgeOpen && selectedId && <Tag color={statusInfo.color}>{statusInfo.label}</Tag>}
            {!knowledgeOpen && <Tooltip content="刷新"><Button aria-label="刷新" shape="circle" icon={<IconRefresh spin={refreshing} />} onClick={() => selectedId && void refreshRun(selectedId)} /></Tooltip>}
            {!knowledgeOpen && selectedId && <Tooltip content={artifactOpen ? '收起成果栏' : '打开成果栏'}><Button aria-label={artifactOpen ? '收起成果栏' : '打开成果栏'} shape="circle" icon={<IconFolder />} onClick={() => setArtifactOpen((value) => !value)} /></Tooltip>}
          </div>
        </header>

        <section className="conversation">
          {knowledgeOpen ? <KnowledgeManager api={api} /> : activeChatId && chatMessages.length ? (
            <GeneralConversation
              messages={chatMessages}
              tasks={tasks}
              runData={runData}
              api={api}
              onStopTask={(runId) => void stopTaskRun(runId)}
              onResumeTask={(runId) => void resumeTaskRun(runId)}
              onRefreshRun={(runId) => void refreshRun(runId)}
              onDeleteExchange={(messageId) => void deleteExchange(messageId)}
            />
          ) : selectedId ? (
            <div className="message-stream">
              <div className="message-row user-message">
                <div className="message-bubble">
                  <p>{current.spec?.input_summary || '执行涡轮叶片一维方案设计与参数优化，并返回可行方案。'}</p>
                </div>
              </div>
              <ToolResultBoundary>
                <DesignRunCard
                  runId={selectedId}
                  task={selectedTask}
                  data={current}
                  api={api}
                  onStop={() => void stopTaskRun(selectedId)}
                  onResume={() => void resumeTaskRun(selectedId)}
                  onRefresh={() => void refreshRun(selectedId)}
                />
              </ToolResultBoundary>
            </div>
          ) : (
            <div className="welcome-state">
              <div className="welcome-orbit"><IconThunderbolt /></div>
              <h2>与悟实对话，让专业设计更简单</h2>
              <p>自动理解任务意图，连接专业知识库与设计工具，从问题解答、方案生成到迭代优化，提供一站式智能设计支持。</p>
              <div className="suggestion-row">
                {SUGGESTIONS.map((item) => (
                  <button key={item.label} onClick={() => setPrompt(item.prompt)}>{item.label}</button>
                ))}
              </div>
              {health?.status === 'degraded' && (
                <div className="readiness-banner">
                  <div className="readiness-title"><IconSettings /><div><strong>运行环境尚未完全就绪</strong><span>可以浏览界面，但启动优化前需完成以下配置。</span></div></div>
                  <div className="readiness-grid">
                    <ReadinessItem label="Docker 引擎" ready={health.docker.reachable} detail={health.docker.reachable ? '连接正常' : '未安装或未启动'} />
                    <ReadinessItem label="THNL 镜像" ready={health.image.exists} detail={health.image.exists ? 'thnl:1.5 已加载' : '需要加载 thnl_bo_1.5_contract_fixed.tar'} />
                    <ReadinessItem label="模型配置" ready={health.config_files.model_configured} detail={health.config_files.model_configured ? '模型地址与密钥已配置' : health.config_files.env_exists ? '需要填写模型密钥' : '缺少 THNL/config/.env'} />
                    <ReadinessItem label="一维设计软件" ready={health.evaluator.reachable && health.evaluator.response?.exe_exists} detail={health.evaluator.reachable ? 'Evaluator 连接正常' : 'Evaluator 未启动'} />
                    <ReadinessItem label="输入契约" ready={health.evaluator.contract?.compatible} detail={health.evaluator.contract?.compatible ? 'THNL 与 Evaluator 模板一致' : `模板不匹配${health.evaluator.contract?.mismatched?.length ? `：${health.evaluator.contract.mismatched.join(', ')}` : ''}`} />
                  </div>
                </div>
              )}
            </div>
          )}
        </section>

        {!knowledgeOpen && <section className="composer">
          <input
            ref={fileInputRef}
            type="file"
            multiple
            hidden
            onChange={(event) => {
              if (event.target.files) void addFiles(event.target.files);
              event.target.value = '';
            }}
          />
          {attachments.length > 0 && (
            <div className="attachment-chips">
              {attachments.map((attachment, index) => (
                <span className="attachment-chip" key={`${attachment.name}-${index}`}>
                  <IconFile />
                  <span>{attachment.name}</span>
                  <button type="button" aria-label="移除附件" onClick={() => removeAttachment(index)}>×</button>
                </span>
              ))}
            </div>
          )}
          <TextArea value={prompt} onChange={setPrompt} autoSize={{ minRows: 2, maxRows: 6 }} placeholder="请输入您的问题或设计需求……" onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); void submitTask(); }
          }} />
          <div className="composer-footer">
            <Tooltip content="添加附件">
              <Button shape="circle" icon={<IconPlus />} onClick={() => fileInputRef.current?.click()} />
            </Tooltip>
            <div className="skill-chip"><IconThunderbolt /><span>智能路由</span><small>WuShi · THNL</small></div>
            <label className="retrieval-mode"><span>资料检索</span><select value={retrievalMode} onChange={(event) => setRetrievalMode(event.target.value as RetrievalMode)}><option value="auto">自动</option><option value="knowledge">知识库问答</option><option value="off">普通对话</option></select></label>
            <span className="composer-tip">Enter 发送 · Shift + Enter 换行</span>
            <Tooltip content="发送问题，系统将自动选择回答或涡轮设计流程">
              <Button type="primary" shape="circle" size="large" icon={<IconSend />} loading={submitting} disabled={!prompt.trim()} onClick={() => void submitTask()} />
            </Tooltip>
          </div>
        </section>}
      </main>

      <aside className={`artifact-panel ${artifactOpen ? 'open' : ''}`}>
        <div className="artifact-resize-handle" onPointerDown={startArtifactResize} />
        <div className="artifact-header">
          <div className="artifact-title"><IconFolder /><span><strong>设计成果</strong><small>实时更新</small></span></div>
          <div className="artifact-actions">
            {selectedId && <Tooltip content="导出当前设计结果截图"><Button aria-label="导出当前设计结果截图" shape="circle" icon={<IconCamera />} loading={capturing} onClick={() => void captureArtifact()} /></Tooltip>}
          </div>
        </div>
        {!selectedId ? <div className="artifact-tabs"><ToolOutputPanel health={health} /></div> : (
          <Tabs defaultActiveTab="overview" className="artifact-tabs">
            <TabPane key="overview" title="概览">
              <div className="panel-scroll">
                <RecommendedSolution data={current.result} />
                <div className="metric-grid">
                  <Metric label="累计评估点" value={progress?.cumulative?.evaluation_point_count ?? counts.result_row_count ?? 0} />
                  <Metric label="累计计算成功" value={progress?.cumulative?.successful_count ?? counts.successful_result_count ?? 0} tone="success" />
                  <Metric label="累计计算失败" value={progress?.cumulative?.failed_count ?? counts.failed_result_count ?? 0} />
                  <Metric label="累计可行方案" value={progress?.cumulative?.feasible_count ?? counts.feasible_result_count ?? 0} tone="primary" />
                </div>
                <div className="detail-section"><h3>任务摘要</h3><p>{current.spec?.input_summary || (current.spec?.ready ? '任务解析完成' : '正在解析设计任务……')}</p></div>
                {status !== 'completed' && current.belief?.validation && !current.belief.validation.passed && <div className="parameter-validation failed"><IconCloseCircle /><span>{current.belief.validation.message} 该认知不会用于新的候选生成。</span></div>}
                <div className="detail-section"><h3>本轮统计</h3>
                  <dl>
                    <div><dt>{progress?.current_batch?.batch_kind || '优化轮次'}</dt><dd>{progress?.current_batch?.round_index ?? progress?.round_index ?? 0}</dd></div>
                    <div><dt>当前候选批次</dt><dd>{current.progress?.current_evaluation?.candidate_id || '—'}</dd></div>
                    <div><dt>本轮评估点</dt><dd>{progress?.current_batch?.evaluation_point_count ?? 0}</dd></div>
                    <div><dt>本轮可行方案</dt><dd>{progress?.current_batch?.feasible_count ?? 0}</dd></div>
                  </dl>
                </div>
                {current.result?.ready && <div className="result-callout"><IconCheckCircle /><div><strong>停止原因</strong><span>{stopReasonText(current.result.result?.stop?.reason)}</span></div></div>}
              </div>
            </TabPane>
            <TabPane key="parameters" title="参数">
              <ParametersPanel spec={current.spec} result={current.result} evaluations={current.evaluations} />
            </TabPane>
            <TabPane key="evaluation" title="迭代">
              <EvaluationPanel data={current.evaluations} rules={current.spec?.objective?.rules} />
            </TabPane>
            <TabPane key="tools" title="工具">
              <ToolOutputPanel progress={progress} candidatePoints={current.candidatePoints} evaluations={current.evaluations} health={health} />
            </TabPane>
            <TabPane key="visualization" title="图表">
              <VisualizationPanel data={current.evaluations} rules={current.spec?.objective?.rules} result={current.result} />
            </TabPane>
            <TabPane key="files" title={`文件 ${current.files?.length ?? 0}`}>
              <div className="panel-scroll"><FileList files={current.files} runId={selectedId} api={api} /></div>
            </TabPane>
          </Tabs>
        )}
      </aside>

      {dragActive && (
        <div className="drag-overlay">
          <div className="drag-overlay-card">
            <IconFile />
            <strong>松开以添加附件</strong>
            <span>文本类附件会进入问答上下文；设计任务会把附件内容写入 input.md。</span>
          </div>
        </div>
      )}

      {sidebarOpen && <button aria-label="关闭侧栏" className="mobile-mask" onClick={() => setSidebarOpen(false)} />}
      {artifactOpen && <button aria-label="关闭成果栏" className="artifact-mask" onClick={() => setArtifactOpen(false)} />}

      <Modal title="重命名对话" visible={Boolean(renameTarget)} onOk={() => void submitRename()} onCancel={() => setRenameTarget(null)} okText="保存" cancelText="取消">
        <Input value={renameValue} onChange={setRenameValue} placeholder="对话标题" />
      </Modal>

      <Modal className="settings-modal" title="THNL 服务设置" visible={settingsOpen} onOk={() => void saveSettings()} onCancel={() => setSettingsOpen(false)} okText="保存并连接" cancelText="取消" confirmLoading={settingsSaving}>
        <div className="settings-section-title"><span>模型接口</span><Button size="mini" loading={defaultRestoring} onClick={() => void restoreDefaultModel()}>恢复最初配置</Button></div>
        <Spin loading={settingsLoading} block>
          <div className="model-settings-grid">
            <label><span>模型类型</span><Select value={modelSettings.model_type} onChange={(value) => setModelSettings((current) => ({ ...current, model_type: value }))} options={[{ label: '云端模型', value: '云端模型' }, { label: '本地模型', value: '本地模型' }]} /></label>
            <label><span>具体模型</span><Select value={modelSettings.vendor} onChange={(value) => setModelSettings((current) => ({ ...current, vendor: value }))} allowCreate options={['BLSc', 'OpenAI', 'DeepSeek', '本地兼容服务', '自定义'].map((value) => ({ label: value, value }))} /></label>
            <label className="settings-wide"><span>模型名称</span><Input value={modelSettings.model} onChange={(value) => setModelSettings((current) => ({ ...current, model: value }))} placeholder="例如 Qwen3.8-Max" /></label>
            <label className="settings-wide"><span>Base URL</span><Input value={modelSettings.base_url} onChange={(value) => setModelSettings((current) => ({ ...current, base_url: value }))} placeholder="https://llmapi.example.com/v1" /></label>
            <label className="settings-wide"><span>API Key</span><Input.Password value={modelApiKey} onChange={setModelApiKey} placeholder={modelSettings.api_key_configured ? `已配置 ${modelSettings.api_key_hint || ''}，留空则不修改` : '请输入 API Key'} /></label>
            <label><span>温度</span><InputNumber value={modelSettings.temperature} min={0} max={2} step={0.1} precision={1} onChange={(value) => setModelSettings((current) => ({ ...current, temperature: Number(value ?? 0.7) }))} /></label>
          </div>
          <p className="settings-help">兼容 OpenAI Chat Completions 的服务可直接填写。API Key 不会回传到浏览器，留空会保留已有密钥。</p>
        </Spin>
        <label className="settings-label">知识库管理令牌（可选）</label>
        <Input.Password value={knowledgeAdminToken} onChange={setKnowledgeAdminToken} placeholder="仅在服务端启用管理令牌时填写" />
        <details className="settings-advanced">
          <summary>高级连接设置</summary>
          <div className="settings-advanced-content">
            <label className="settings-label">任务 API 地址</label>
            <Input value={draftBaseUrl} onChange={setDraftBaseUrl} placeholder={DEFAULT_API_URL} />
            <p className="settings-help">仅在远程部署或端口变化时修改。默认地址为 {DEFAULT_API_URL}。</p>
          </div>
        </details>
        {health && <div className="settings-health">
          <ReadinessItem label="Docker 引擎" ready={health.docker.reachable} detail={health.docker.reachable ? '连接正常' : health.docker.error || '不可用'} />
          <ReadinessItem label="THNL 镜像" ready={health.image.exists} detail={health.image.exists ? '已加载' : '未加载'} />
          <ReadinessItem label="模型配置" ready={health.config_files.model_configured} detail={health.config_files.model_configured ? '已配置' : health.config_files.env_exists ? '配置文件存在，但模型密钥为空' : health.config_files.env_path || '缺少 .env'} />
          <ReadinessItem label="一维设计软件" ready={health.evaluator.reachable} detail={health.evaluator.reachable ? 'Evaluator 已连接' : health.evaluator.error || '不可用'} />
          <ReadinessItem label="输入契约" ready={health.evaluator.contract?.compatible} detail={health.evaluator.contract?.compatible ? '模板指纹一致' : `模板不匹配${health.evaluator.contract?.mismatched?.length ? `：${health.evaluator.contract.mismatched.join(', ')}` : ''}`} />
          <ReadinessItem label="知识库接口" ready={Boolean(knowledgeStatus?.configured)} detail={knowledgeStatus?.configured ? `已接入 ${knowledgeStatus.provider} 知识服务` : '知识服务未配置'} />
        </div>}
      </Modal>
    </div>
  );
}

