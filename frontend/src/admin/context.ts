import type { Row } from '../services/types';
import type { AdminScreen } from './types';

/** Tabs are views of one object. All other query changes select a new context. */
export function objectRoute(pathname: string, search: string) {
  const query = new URLSearchParams(search);
  query.delete('tab');
  query.sort();
  const routePath = pathname.replace(/^\/rehab(?=\/|$)/, '') || '/';
  return `${routePath}?${query}`;
}

export function nativeDefaults(source: string, native: Row, datasets: Row): Row {
  const base: Row = {
    target_name: native.name,
    expected_source_version: native.modified || datasets.source_version,
    source_reference: native.source_reference || native.name,
    company: native.company,
    department: native.department,
    operation: 'Update',
  };
  const mappings: Record<string, Row> = {
    staff: {
      staff: native.name,
      user: native.user_id,
      employee: native.employee,
      full_name: native.practitioner_name,
    },
    employees: { employee: native.name, full_name: native.employee_name, user: native.user_id },
    departments: {
      target_doctype: 'Medical Department',
      label: native.department || native.name,
      code: native.name,
    },
    teams: {
      target_doctype: 'Rehab Therapy Team',
      label: native.team_name,
      members: native.members,
      code: native.name,
    },
    therapy_types: {
      target_doctype: 'Therapy Type',
      label: native.therapy_type,
      duration: native.default_duration,
      code: native.name,
      authority: 'Local',
    },
    acupoints: {
      target_doctype: 'Rehab Acupoint',
      label: native.entry_name,
      code: native.standard_code,
      entry_kind: native.entry_kind,
      meridian: native.meridian,
      location: native.location,
      authority: native.authority || native.source_system,
      source_version: native.source_version,
    },
    resources: {
      target_doctype: 'Rehab Resource',
      label: native.resource_name,
      code: native.name,
      resource_type: native.resource_type,
      native_service_unit: native.native_service_unit,
      area: native.area,
      portable: native.portable,
      authority: 'Local',
    },
    shifts: {
      staff: native.therapist,
      therapy_type: native.therapy_type,
      valid_from: native.starts_at,
      valid_to: native.ends_at,
      evidence_reference: native.credential_reference,
    },
    roles: {
      copy_from: native.name,
      role_name: '',
      role_code: '',
      operation: 'Create',
      matrix: (datasets.matrix || []).map((row: Row) => ({
        ...row,
        doctype: row.doctype || row.parent,
        ...Object.fromEntries(
          [
            'read',
            'write',
            'create',
            'print',
            'export',
            'submit',
            'cancel',
            'delete',
            'share',
            'if_owner',
          ].map((key) => [key, row[key] === true || row[key] === 1]),
        ),
      })),
    },
  };
  return Object.fromEntries(
    Object.entries({ ...base, ...mappings[source] }).filter(([, value]) => value !== undefined),
  );
}

/** Personnel output authorization is a real record in the existing output state. */
export function outputScreen(base: AdminScreen, record?: Row): AdminScreen {
  const reviewing = record?.status === 'Pending Review';
  return {
    ...base,
    kind: 'export_permission',
    title: '导出与打印独立授权',
    layout: reviewing ? 'review' : 'form',
    defaults: undefined,
    reviewChoices: reviewing
      ? [
          { value: 'approve', label: '同意限定用途与有效期的输出授权' },
          { value: 'return', label: '退回补充授权依据' },
        ]
      : undefined,
    views: [
      {
        key: 'output',
        title: '输出权限',
        main: {
          title: '人员输出授权',
          type: 'form',
          fields: [
            'staff',
            'purpose',
            'scope',
            { key: 'target_doctype', label: '允许输出的业务对象', type: 'select', required: true },
            { key: 'output_actions', label: '独立输出动作', type: 'select', required: true },
            'valid_from',
            'valid_to',
          ],
        },
        side: reviewing
          ? {
              title: '本次授权审核',
              type: 'form',
              fields: [
                { key: 'review_decision', label: '审核结论', required: true },
                { key: 'review_comment', label: '本次审核意见', type: 'textarea', required: true },
              ],
            }
          : { title: '审批与授权历史', type: 'timeline', dataset: 'events' },
      },
    ],
    actions: reviewing
      ? [
          { label: '同意输出授权', action: 'approve', primary: true },
          { label: '退回修改', action: 'return' },
        ]
      : [
          { label: '保存授权草稿', action: 'save' },
          { label: '提交独立审核', action: 'submit', primary: true },
        ],
    note: '此申请只授予明确的打印或导出动作。原岗位读取权限和患者数据范围继续核验，到期收回本申请的授权。',
  };
}
