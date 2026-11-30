import { get } from '../ChargeCatalog/service';
import { taskPost } from '../TherapyCatalog/taskService';

export const stages: Record<string, string> = {
  Initial: '初评',
  Interim: '中期评估',
  Final: '终期评估',
};
export const statuses: Record<string, string> = {
  Assigned: '待评估',
  'In Progress': '填写中',
  Completed: '已完成',
  Cancelled: '已取消',
};
export type Task = {
  name: string;
  patient: string;
  patient_name: string;
  assessment_template: string;
  stage: string;
  status: string;
  due_date: string;
  assigned_to: string;
};
export type Question = {
  idx: number;
  parameter: string;
  description?: string;
  minimum_score: number;
  maximum_score: number;
  answered: number;
  score: number | null;
  allowed_scores_json?: string;
};
export type RuleResult = {
  ready: boolean;
  total: number;
  active: number;
  answered: number;
  dimensions: { label: string; score: string }[];
  grades?: { total?: { label: string } | null };
  norm?: { status: string; value?: string };
  trace: {
    idx: number;
    state: 'Skipped' | 'Answered' | 'Unanswered';
    required: boolean;
  }[];
};
export type TaskResult = {
  task: Task & {
    modified: string;
    responses: Question[];
    total_score?: number;
    assessed_at?: string;
    conclusion?: string;
    recommendations?: string;
    rule_context?: object;
    rule_result?: RuleResult;
  };
  capabilities: { can_edit: boolean; can_submit: boolean };
};
export type Workspace = TaskResult & {
  identity: {
    name: string;
    patient_name: string;
    scope_label: string;
    episode?: { name: string };
  };
  timezone: string;
};
export type Answer = { idx: number; answered: 0 | 1; score: number | null };
export type QueueFilters = {
  search: string;
  scope: string;
  view: string;
  page: number;
};
const workbench = 'assessment_workbench_api';
export const listTasks = (filters: QueueFilters) =>
  get<{ tasks: Task[]; has_more: boolean }>(workbench, 'get_tasks', {
    ...filters,
    patient: '',
  });
export const workspace = (name: string) =>
  get<Workspace>(workbench, 'get_workspace', { name });
export const previewRules = (
  name: string,
  expected_modified: string,
  responses: Answer[],
) =>
  taskPost<RuleResult>('assessment_api', 'preview_rule_score', {
    name,
    expected_modified,
    responses,
  });
export const writeAssessment = (
  submit: boolean,
  values: {
    name: string;
    expected_modified: string;
    assessed_at: string;
    responses: Answer[];
    conclusion: string;
    recommendations: string;
  },
) => taskPost<TaskResult>(workbench, submit ? 'submit' : 'save_draft', values);

export function initialScores(rows: Question[]) {
  return Object.fromEntries(
    rows.map((row) => [row.idx, row.answered ? row.score : null]),
  ) as Record<number, number | null>;
}

export function answerRows(
  rows: Question[],
  scores: Record<number, number | null>,
  rule?: RuleResult,
): Answer[] {
  const skipped = new Set(
    rule?.trace.filter((row) => row.state === 'Skipped').map((row) => row.idx),
  );
  return rows.map((row) => {
    const score = skipped.has(row.idx) ? null : (scores[row.idx] ?? null);
    return { idx: row.idx, answered: score === null ? 0 : 1, score };
  });
}

export function scoreOptions(
  question: Question,
): { value: number; label: string }[] {
  const choices: unknown = JSON.parse(question.allowed_scores_json || '[]');
  if (
    !Array.isArray(choices) ||
    choices.some(
      (c) => !Number.isInteger(c?.score) || typeof c.label !== 'string',
    )
  ) {
    throw new Error('冻结评分选项异常，请核对量表版本。');
  }
  return choices.map((c) => ({
    value: c.score,
    label: `${c.score} 分 · ${c.label}`,
  }));
}
