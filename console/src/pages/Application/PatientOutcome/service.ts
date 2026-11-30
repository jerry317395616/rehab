import { request } from '@umijs/max';
import { get, post } from '../ChargeCatalog/service';

export type Episode = {
  name: string;
  title: string;
  modified: string;
  status: string;
  close_reason?: string;
};
export type Context = { patient: string; encounter: string; episode: string };
export type Option = { value: string; label: string };
export type Summary = {
  assessment: string;
  goals: string;
  treatment: string;
  outcome: string;
  followup: string;
};
export type CaseNote = {
  name: string;
  status: string;
  revision: number;
  can_edit: boolean;
  payload: { title: string; summary: Summary; participants: string[] };
};
export type ChartText = {
  communication_target: string;
  participants: string;
  occurred_at: string;
  body: string;
  late_reason: string;
};
export type Chart = {
  name: string;
  author: string;
  status: string;
  modified: string;
  content: ChartText & {
    medical_template_snapshot?: { title: string; revision: number };
  };
};
export type Assessment = {
  name: string;
  stage: string;
  template_name_snapshot?: string;
  assessment_template?: string;
  template_digest?: string;
  validity: 'Current' | 'Superseded' | 'Voided';
  score_algorithm?: string;
  assessed_at?: string;
  total_score?: number;
  scale_min?: number;
  scale_max?: number;
  conclusion?: string;
  linked: boolean;
};
export type Workspace = {
  actor: string;
  episode: Episode;
  assessments: Assessment[] | null;
  summaries: CaseNote[];
  documents: Chart[] | null;
  templates: Option[];
  can_write_document: boolean;
  can_write_summary: boolean;
  can_manage: boolean;
};
export type Activity = 'idle' | 'dirty' | 'saving';
export type DocumentState = {
  name: string;
  expected: string;
  digest: string;
  signature: string;
  archive: string;
  request_name?: string;
  can_sign: boolean;
  can_archive: boolean;
  archive_ready: boolean;
  can_query: boolean;
};
export const documentState = (ctx: Context, name: string) =>
  get<DocumentState>('patient_outcome_console', 'document_state', {
    ...ctx,
    name,
  });
export type Followup = {
  plans: { name: string; title: string; status: string }[];
  options: {
    templates: { name: string; title: string }[];
    assignees: { name: string; full_name: string; role: string }[];
  };
};
const api = 'patient_outcome_console';
export const courses = (patient: string, encounter: string) =>
  get<Episode[]>(api, 'episodes', { patient, encounter });
export const workspace = (ctx: Context) =>
  get<Workspace>(api, 'workspace', ctx);
export const recipients = (ctx: Context) =>
  get<{ name: string; full_name: string }[]>(api, 'participants', ctx);
export const apply = (
  ctx: Context,
  action: string,
  payload: Record<string, unknown>,
  id: string,
) =>
  post<{ name?: string; status?: string; message?: string }>(api, 'apply', {
    ...ctx,
    ...payload,
    action,
    request: id,
  });
export const renderTemplate = (ctx: Context, template: string) =>
  get<{ rendered: string }>('medical_templates', 'document_options', {
    ...ctx,
    template,
    kind: 'Communication',
  });
async function direct<T>(method: string, data: object) {
  return (
    await request<{ message: T }>(
      `/api/method/rehab.patient_v7_api.${method}`,
      { method: 'POST', data, skipErrorHandler: true },
    )
  ).message;
}
export const followupOptions = (ctx: Context) =>
  direct<Followup>('followup_context', {
    patient: ctx.patient,
    encounter: ctx.encounter,
  });
export const handoff = (ctx: Context, fields: object, id: string) =>
  direct<{ name: string; message: string }>('command', {
    action: 'followup_create',
    request: id,
    data: { patient: ctx.patient, encounter: ctx.encounter, ...fields },
  });

export const emptySummary: Summary = {
  assessment: '',
  goals: '',
  treatment: '',
  outcome: '',
  followup: '',
};
export const emptyChart: ChartText = {
  communication_target: '',
  participants: '',
  occurred_at: '',
  body: '',
  late_reason: '',
};
export const summaryLabels: Record<keyof Summary, string> = {
  assessment: '评估发现',
  goals: '康复目标与达成情况',
  treatment: '治疗经过',
  outcome: '疗效与当前功能',
  followup: '后续安排与随访交接',
};
