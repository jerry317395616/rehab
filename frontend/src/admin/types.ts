import type { Field, Row } from '../services/types';

export type AdminColumn = { key: string; title: string; status?: boolean; width?: number };
export type AdminField = string | (Partial<Field> & { key: string; label: string });
export type AdminPanel = {
  title: string;
  type: 'form' | 'table' | 'facts' | 'timeline' | 'matrix' | 'checks' | 'evidence';
  /** Server-projected dataset; empty data stays empty, never populate with prototype examples. */
  dataset?: string;
  fields?: AdminField[];
  columns?: AdminColumn[];
  note?: string;
};
export type AdminView = {
  key: string;
  title: string;
  main: AdminPanel;
  side?: AdminPanel;
  note?: string;
};
export type AdminAction = {
  label: string;
  action:
    | 'navigate'
    | 'save'
    | 'submit'
    | 'approve'
    | 'return'
    | 'activate'
    | 'revoke'
    | 'preview'
    | 'simulate'
    | 'assign'
    | 'start'
    | 'feedback'
    | 'verify'
    | 'download'
    | 'copy'
    | 'retry'
    | 'query_receipt'
    | 'cancel'
    | 'impact'
    | 'execute'
    | 'rollback'
    | 'record_execution'
    | 'record_rollback'
    | 'verify_execution'
    | 'verify_restore'
    | 'simulate_permissions'
    | 'resource_impact'
    | 'run_migration'
    | 'verify_migration'
    | 'test_mapping'
    | 'apply_master'
    | 'acupoint_preview'
    | 'acupoint_approve'
    | 'staff_change_prepare'
    | 'record_remote_session'
    | 'verify_remote_session'
    | 'inspection_issue'
    | 'save_feedback'
    | 'record_retest';
  to?: string;
  primary?: boolean;
  danger?: boolean;
  requires?: 'record' | 'native' | 'selection';
  /** Context carried through navigation, never treated as a server-side authorization. */
  defaults?: Row;
};
export type AdminScreen = {
  id: string;
  title: string;
  kind: string;
  layout: 'list' | 'form' | 'review' | 'detail' | 'timeline' | 'steps' | 'login';
  source?: string;
  mode?: 'native' | 'records' | 'events';
  kinds?: string[];
  status?: string;
  defaults?: Row;
  filterLabels?: string[];
  listTabs?: {
    key: string;
    title: string;
    dataset?: string;
    source?: string;
    mode?: 'native' | 'records' | 'events';
    kinds?: string[];
    status?: string;
  }[];
  tree?: 'organization' | 'dictionary';
  views: AdminView[];
  actions: AdminAction[];
  steps?: string[];
  reviewChoices?: { value: string; label: string }[];
  note?: string;
};
