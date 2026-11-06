import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import {
  Alert,
  Button,
  Checkbox,
  Col,
  DatePicker,
  Form,
  Row as GridRow,
  Input,
  Radio,
  Select,
  Space,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useEffect } from 'react';
import type { Row } from '../services/types';
import { InspectionFeedback, SecurityFeedback } from './OperationsFields';

type Props = { action: string; kind: string; record?: Row; form: any; options: Row };

export const actionChecklists: Record<string, { key: string; title: string; guidance: string }[]> = {
  verify_execution: [
    { key: 'version', title: '实际版本', guidance: '核对实际应用版本及发布或回退执行编号。' },
    { key: 'login', title: '登录与权限', guidance: '核对原认证入口、现有岗位及患者范围。' },
    { key: 'business', title: '业务恢复', guidance: '核对实际关键业务、在途记录与相关接口。' },
    { key: 'evidence', title: '历史证据', guidance: '核对档案、附件及签名等历史证据可读。' },
    { key: 'new_business', title: '窗口内新增业务', guidance: '逐项核对发布或回退窗口新增记录持续保留。' },
  ],
  verify_restore: [
    { key: 'database', title: '数据库内容', guidance: '在批准的隔离环境核对实际恢复的业务记录。' },
    { key: 'relationships', title: '关联关系', guidance: '核对患者、就诊、疗程和明细的对应关系。' },
    { key: 'attachments', title: '附件完整性', guidance: '核对附件数量、摘要及实际可读性。' },
    { key: 'signatures', title: '签名历史', guidance: '核对原签署证据及其文书版本关系。' },
  ],
  record_retest: [
    { key: 'access', title: '访问范围复测', guidance: '验证允许范围与越权请求的实际处理结果。' },
    { key: 'output', title: '输出权限复测', guidance: '核对导出、打印及附件下载范围。' },
    { key: 'expiry', title: '到期失效复测', guidance: '核对临时权限到期后原会话的实际权限。' },
    { key: 'revocation', title: '撤销生效复测', guidance: '核对选定授权撤销后原链接和后续请求。' },
  ],
};
const dateTimeKeys = new Set(['started_at', 'finished_at', 'backup_verified_at']);
const actualEvidenceActions = new Set([
  'feedback',
  'verify',
  'record_retest',
  'record_execution',
  'record_rollback',
  'verify_execution',
  'verify_restore',
  'run_migration',
  'verify_migration',
  'record_remote_session',
  'verify_remote_session',
]);
const normalizedAction = (action: string) =>
  action === 'execute' ? 'record_execution' : action === 'rollback' ? 'record_rollback' : action;
const required = (label: string) => [{ required: true, message: `请填写${label}。` }];
const actualDate = (label: string) => [
  { required: true, message: `请填写${label}。` },
  {
    validator: (_rule: unknown, value: unknown) =>
      !value || (dayjs(value as any).isValid() && !dayjs(value as any).isAfter(dayjs()))
        ? Promise.resolve()
        : Promise.reject(new Error(`${label}必须是已经发生的有效时间。`)),
  },
];
const affirmative = (label: string) => [
  {
    validator: (_rule: unknown, value: unknown) =>
      value === true ? Promise.resolve() : Promise.reject(new Error(label)),
  },
];

/** Serialize only action-form values, without inventing outcome, checks or times. */
export function serializeActionExtra(action: string, values: Row): Row {
  const result: Row = {};
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined) continue;
    if ((dateTimeKeys.has(key) || key === 'report_date') && value !== null && value !== '') {
      const parsed = dayjs(value);
      if (!parsed.isValid()) throw new Error('实际日期或时间无效，请重新核对。');
      result[key] = parsed.format(key === 'report_date' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:mm:ss');
    } else if (key === 'checks' && Array.isArray(value)) {
      result[key] = value.map((row) => ({
        key: row.key,
        passed: row.passed,
        evidence: String(row.evidence || '').trim(),
      }));
    } else if (key === 'inspection_checks' && Array.isArray(value)) {
      result[key] = value.map((row) => ({
        ...row,
        ...(row.occurred_at ? { occurred_at: dayjs(row.occurred_at).format('YYYY-MM-DD HH:mm:ss') } : {}),
      }));
    } else if (key === 'permission_cases' && Array.isArray(value)) {
      result[key] = value.map((row) => ({
        doctype: row.doctype,
        name: String(row.name || '').trim(),
        action: row.action,
        expected: row.expected,
      }));
    } else result[key] = typeof value === 'string' ? value.trim() : value;
  }
  const expected = actionChecklists[normalizedAction(action)];
  if (
    expected &&
    result.checks &&
    (result.checks.length !== expected.length ||
      result.checks.some((row: Row, index: number) => row.key !== expected[index]?.key))
  ) {
    throw new Error('核验清单发生变化，请重新打开当前操作。');
  }
  return result;
}

function ActualChecks({ action }: { action: string }) {
  const checks = actionChecklists[action] || [];
  return (
    <Form.List name="checks" initialValue={checks.map((item) => ({ key: item.key }))}>
      {(fields) => (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          {fields.map((field, index) => {
            const item = checks[index];
            if (!item) return null;
            return (
              <div className="admin-action-check" key={field.key}>
                <Typography.Text strong>
                  {index + 1}. {item.title}
                </Typography.Text>
                <Typography.Paragraph type="secondary">{item.guidance}</Typography.Paragraph>
                <Form.Item name={[field.name, 'key']} hidden>
                  <Input />
                </Form.Item>
                <Form.Item
                  name={[field.name, 'passed']}
                  label={`${item.title}实际结论`}
                  rules={[
                    {
                      validator: (_rule, value) =>
                        typeof value === 'boolean'
                          ? Promise.resolve()
                          : Promise.reject(new Error('请明确选择本项实际结论。')),
                    },
                  ]}
                >
                  <Radio.Group
                    options={[
                      { value: true, label: '通过' },
                      { value: false, label: '未通过' },
                    ]}
                  />
                </Form.Item>
                <Form.Item
                  name={[field.name, 'evidence']}
                  label={`${item.title}证据`}
                  rules={required('对应实际证据编号或核对记录')}
                >
                  <Input.TextArea
                    rows={2}
                    maxLength={1500}
                    placeholder="填写本项实际结果对应的证据，不沿用其他项目结论"
                  />
                </Form.Item>
              </div>
            );
          })}
        </Space>
      )}
    </Form.List>
  );
}

function PermissionCases({ options }: { options: Row }) {
  const objects = (options.permission_doctypes || options.grantable_doctypes || []).map((item: any) =>
    typeof item === 'string' ? { value: item, label: item } : item,
  );
  const actions = [
    { value: 'read', label: '查看' },
    { value: 'write', label: '修改' },
    { value: 'create', label: '新增' },
    { value: 'print', label: '打印' },
    { value: 'export', label: '导出' },
  ];
  return (
    <>
      <Form.Item name="staff" label="实际核验人员" rules={required('实际核验人员')}>
        <Select showSearch optionFilterProp="label" options={options.staff || options.users || []} />
      </Form.Item>
      <Form.List
        name="permission_cases"
        initialValue={[{}]}
        rules={[
          {
            validator: async (_rule, value) => {
              if (!Array.isArray(value) || !value.length || value.length > 50)
                throw new Error('请选择 1 至 50 项核验对象。');
            },
          },
        ]}
      >
        {(fields, { add, remove }, { errors }) => (
          <>
            {fields.map((field, index) => (
              <div className="admin-action-check" key={field.key}>
                <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                  <Typography.Text strong>核验对象 {index + 1}</Typography.Text>
                  <Button
                    type="text"
                    danger
                    icon={<DeleteOutlined />}
                    disabled={fields.length <= 1}
                    onClick={() => remove(field.name)}
                    aria-label={`移除第${index + 1}项核验对象`}
                  />
                </Space>
                <GridRow gutter={16}>
                  <Col xs={24} md={12}>
                    <Form.Item
                      name={[field.name, 'doctype']}
                      label="业务对象类型"
                      rules={required('业务对象类型')}
                    >
                      <Select showSearch optionFilterProp="label" options={objects} />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={12}>
                    <Form.Item name={[field.name, 'name']} label="原记录编号" rules={required('原记录编号')}>
                      <Input maxLength={140} />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={12}>
                    <Form.Item name={[field.name, 'action']} label="核验动作" rules={required('核验动作')}>
                      <Select options={actions} />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={12}>
                    <Form.Item
                      name={[field.name, 'expected']}
                      label="预期权限"
                      rules={[
                        {
                          validator: (_rule, value) =>
                            typeof value === 'boolean'
                              ? Promise.resolve()
                              : Promise.reject(new Error('请选择明确的预期结果。')),
                        },
                      ]}
                    >
                      <Radio.Group
                        options={[
                          { value: true, label: '允许' },
                          { value: false, label: '拒绝' },
                        ]}
                      />
                    </Form.Item>
                  </Col>
                </GridRow>
              </div>
            ))}
            <Form.ErrorList errors={errors} />
            <Button
              block
              type="dashed"
              icon={<PlusOutlined />}
              disabled={fields.length >= 50}
              onClick={() => add({})}
            >
              添加核验对象
            </Button>
          </>
        )}
      </Form.List>
      <Alert
        showIcon
        type="info"
        message="检查使用该人员当前真实权限。未发布草稿不会自动授予权限，模拟也不会改动角色或患者范围。"
      />
    </>
  );
}

export function AdminActionFields({ action: requested, kind, record, form, options }: Props) {
  const action = normalizedAction(requested);
  const isExecution = action === 'record_execution' || action === 'record_rollback';
  const source = record?.data || {};
  const checkAction = action === 'verify' && kind === 'security_issue' ? 'record_retest' : action;
  const recordName = record?.name;
  const previewDigest = record?.result?.acupoint_review?.digest;
  useEffect(() => {
    if (!recordName) return;
    const checks = actionChecklists[checkAction];
    if (checks)
      form.setFieldValue(
        'checks',
        checks.map((item) => ({ key: item.key })),
      );
  }, [checkAction, recordName, form]);
  useEffect(() => {
    if (action === 'acupoint_approve') {
      form.setFieldsValue({ expected_digest: previewDigest, confirmed: undefined });
    }
  }, [action, previewDigest, form]);
  useEffect(() => {
    if (!recordName || !['feedback', 'save_feedback'].includes(action)) return;
    const draft = record?.result?.feedback_draft || {};
    form.setFieldsValue(
      Object.fromEntries(
        Object.entries(draft).filter(([key]) => !['actor', 'at', 'data_digest'].includes(key)),
      ),
    );
    if (kind === 'inspection') {
      const saved: Row[] = draft.inspection_checks || [];
      form.setFieldValue(
        'inspection_checks',
        (record?.data?.checks || []).map((item: Row) => {
          const row = saved.find((entry) => entry.key === item.key) || {};
          return {
            ...row,
            key: item.key,
            ...(row.occurred_at ? { occurred_at: dayjs(row.occurred_at) } : {}),
          };
        }),
      );
    }
  }, [action, kind, recordName, record?.result?.feedback_draft, record?.data?.checks, form]);
  const startRules = actualDate('实际开始时间');
  const finishRules = [
    ...actualDate('实际结束时间'),
    {
      validator: (_rule: unknown, value: unknown) =>
        !value ||
        !form.getFieldValue('started_at') ||
        !dayjs(value as any).isBefore(dayjs(form.getFieldValue('started_at')))
          ? Promise.resolve()
          : Promise.reject(new Error('实际结束时间不能早于实际开始时间。')),
    },
  ];
  if (action === 'download')
    return (
      <>
        <Alert
          type="info"
          showIcon
          message={
            kind === 'dictionary_import'
              ? '只输出当前字典导入版本的异常行，下载时再次核验本人权限和有效期。'
              : kind === 'rule'
                ? '只输出当前规则版本的模拟结论，不输出模拟输入或临床正文。'
                : '只输出所选原事件的必要元数据；下载时再次核验本人权限、来源和有效期。'
          }
        />
        <Form.Item
          name="purpose"
          label="本次实际输出用途"
          rules={[
            { required: true, whitespace: true, min: 5, max: 500, message: '请填写5至500字的实际输出用途。' },
          ]}
        >
          <Input.TextArea rows={4} minLength={5} maxLength={500} showCount />
        </Form.Item>
      </>
    );
  return (
    <Space direction="vertical" size={14} style={{ width: '100%' }}>
      {action === 'submit' && kind !== 'release' && (
        <Form.Item name="reviewer" label="指定独立审核人" rules={required('指定独立审核人')}>
          <Select
            showSearch
            optionFilterProp="label"
            options={(options.users || []).filter(
              (user: Row) =>
                ![options.current_user, record?.created_by, record?.last_edited_by].includes(user.value),
            )}
          />
        </Form.Item>
      )}
      {action === 'approve' && kind === 'rule' && source.domain === '筛查' && (
        <Form.Item
          name="confirmed"
          valuePropName="checked"
          rules={affirmative('请确认已按专业依据逐项核验本次筛查规则。')}
        >
          <Checkbox>我已核对当前筛查规则的临床依据、阈值、适用人群与模拟结果，并确认本次版本</Checkbox>
        </Form.Item>
      )}
      {action === 'submit' &&
        kind === 'dictionary' &&
        source.target_name &&
        ['Rehab Resource', 'Therapy Type', 'Healthcare Service Unit'].includes(source.target_doctype) && (
          <Form.Item
            name="impact_acknowledged"
            valuePropName="checked"
            rules={affirmative('请核对预约影响预览及后续处理安排。')}
          >
            <Checkbox>已核对本次预约影响预览，保留原任务并安排后续处理</Checkbox>
          </Form.Item>
        )}
      {action === 'assign' && (
        <Form.Item name="user" label="岗位分配对象" rules={required('岗位分配对象')}>
          <Select showSearch optionFilterProp="label" options={options.users || []} />
        </Form.Item>
      )}
      {action === 'simulate_permissions' && <PermissionCases options={options} />}
      {action === 'acupoint_approve' && (
        <>
          <Alert
            showIcon
            type="info"
            message="先核对本次来源预览及所有拟启用词条；确认仅对当前摘要对应的来源版本生效。"
          />
          <Form.Item
            name="expected_digest"
            label="本次来源预览摘要"
            initialValue={record?.result?.acupoint_review?.digest}
            rules={required('当前来源预览摘要')}
          >
            <Input readOnly placeholder="请先完成来源预览" />
          </Form.Item>
          <Form.Item
            name="confirmed"
            valuePropName="checked"
            rules={affirmative('请明确确认已核对当前来源词条。')}
          >
            <Checkbox>我已核对本次来源、定位依据和拟启用词条范围</Checkbox>
          </Form.Item>
        </>
      )}
      {isExecution && (
        <>
          <Alert
            showIcon
            type="info"
            message={
              kind === 'restore_drill'
                ? '这里只登记已在获批隔离目标完成的实际恢复证据，不执行恢复命令。'
                : '这里只登记实际发布或回退结果，不执行部署命令。时间与结果须来自实际执行记录。'
            }
          />
          <GridRow gutter={16}>
            <Col xs={24} md={12}>
              <Form.Item name="execution_id" label="实际执行编号" rules={required('实际执行编号')}>
                <Input maxLength={140} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item
                name="environment"
                label={kind === 'restore_drill' ? '实际隔离目标' : '实际执行环境'}
                rules={required('实际执行环境')}
              >
                <Input
                  maxLength={300}
                  placeholder={
                    kind === 'restore_drill' ? source.isolated_target : source.environment || 'rehab.myyr.top'
                  }
                />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item name="started_at" label="实际开始时间" rules={startRules}>
                <DatePicker showTime format="YYYY-MM-DD HH:mm:ss" style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item
                name="finished_at"
                label="实际结束时间"
                dependencies={['started_at']}
                rules={finishRules}
              >
                <DatePicker showTime format="YYYY-MM-DD HH:mm:ss" style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col span={24}>
              <Form.Item name="outcome" label="实际执行结果" rules={required('实际执行结果')}>
                <Radio.Group
                  options={[
                    { value: 'Succeeded', label: '成功' },
                    { value: 'Failed', label: '明确失败' },
                    { value: 'Unknown', label: '待核实' },
                  ]}
                />
              </Form.Item>
            </Col>
          </GridRow>
          {kind === 'release' && (
            <GridRow gutter={16}>
              <Col xs={24} md={12}>
                <Form.Item name="backup_reference" label="执行前备份编号" rules={required('执行前备份编号')}>
                  <Input maxLength={300} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item
                  name="backup_verified_at"
                  label="备份实际核验时间"
                  dependencies={['started_at']}
                  rules={[
                    ...actualDate('备份实际核验时间'),
                    {
                      validator: (_rule, value) =>
                        !value ||
                        !form.getFieldValue('started_at') ||
                        !dayjs(value).isAfter(dayjs(form.getFieldValue('started_at')))
                          ? Promise.resolve()
                          : Promise.reject(new Error('备份必须在实际执行开始前核验。')),
                    },
                  ]}
                >
                  <DatePicker showTime format="YYYY-MM-DD HH:mm:ss" style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col span={24}>
                <Form.Item
                  name="deployed_version"
                  label={action === 'record_rollback' ? '实际回退后版本' : '实际部署版本'}
                  rules={required('实际应用版本')}
                >
                  <Input
                    maxLength={140}
                    placeholder={
                      action === 'record_execution'
                        ? `本次批准版本：${source.app_version || '请核对原计划'}`
                        : '填写实际回退后的版本，不覆盖原发布结果'
                    }
                  />
                </Form.Item>
              </Col>
            </GridRow>
          )}
          {action === 'record_rollback' && (
            <>
              <Form.Item
                name="new_business_evidence"
                label="升级窗口新增业务保留证据"
                rules={required('新增业务保留证据')}
              >
                <Input.TextArea rows={3} maxLength={2000} />
              </Form.Item>
              <Form.Item
                name="preserves_new_business"
                valuePropName="checked"
                rules={affirmative('须明确确认新增业务已持续保留。')}
              >
                <Checkbox>已核对升级窗口新增业务保留，未以旧数据库覆盖新增事实</Checkbox>
              </Form.Item>
            </>
          )}
          {kind === 'restore_drill' && (
            <Form.Item
              name="isolated_confirmed"
              valuePropName="checked"
              rules={affirmative('请明确确认使用获批隔离目标。')}
            >
              <Checkbox>本次恢复只在获批隔离目标进行，未覆盖生产站点</Checkbox>
            </Form.Item>
          )}
        </>
      )}
      {actionChecklists[checkAction] && (
        <ActualChecks key={`${checkAction}-${record?.name || ''}`} action={checkAction} />
      )}
      {action === 'feedback' && kind === 'security_check' && (
        <Form.Item name="report_date" label="正式报告日期" rules={actualDate('正式报告日期')}>
          <DatePicker format="YYYY-MM-DD" style={{ width: '100%' }} />
        </Form.Item>
      )}
      {['feedback', 'save_feedback'].includes(action) && kind === 'inspection' && (
        <InspectionFeedback
          record={record}
          form={form}
          options={options}
          draft={action === 'save_feedback'}
        />
      )}
      {['feedback', 'save_feedback'].includes(action) && kind === 'security_issue' && (
        <SecurityFeedback record={record} form={form} draft={action === 'save_feedback'} />
      )}
      {action === 'inspection_issue' && (
        <Form.Item name="check_key" label="已记录异常的检查项" rules={required('异常检查项')}>
          <Select
            options={(record?.result?.inspection_report?.checks || [])
              .filter((item: Row) => item.state === 'Fail' || (item.state === 'Pass' && item.existing_issue))
              .map((item: Row) => ({
                value: item.key,
                label:
                  item.name ||
                  (source.checks || []).find((row: Row) => row.key === item.key)?.name ||
                  item.key,
              }))}
          />
        </Form.Item>
      )}
      {action === 'record_remote_session' && (
        <>
          <Alert
            type="info"
            showIcon
            message="登记已发生的院内远程会话及录像关联；系统不会据此自动确认外部平台录像已经核验。"
          />
          <Form.Item name="session_id" label="实际远程会话编号" rules={required('实际远程会话编号')}>
            <Input maxLength={140} />
          </Form.Item>
          <GridRow gutter={16}>
            <Col xs={24} md={12}>
              <Form.Item name="started_at" label="实际会话开始" rules={startRules}>
                <DatePicker showTime format="YYYY-MM-DD HH:mm:ss" style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item
                name="finished_at"
                label="实际会话结束"
                dependencies={['started_at']}
                rules={finishRules}
              >
                <DatePicker showTime format="YYYY-MM-DD HH:mm:ss" style={{ width: '100%' }} />
              </Form.Item>
            </Col>
          </GridRow>
          <Form.Item name="recording_reference" label="录像关联编号" rules={required('录像关联编号')}>
            <Input maxLength={300} />
          </Form.Item>
          <Form.Item
            name="recording_url"
            label="院内录像位置（可选）"
            rules={[{ type: 'url', message: '请填写完整的有效链接。' }]}
          >
            <Input maxLength={1000} />
          </Form.Item>
        </>
      )}
      {action === 'verify_remote_session' && (
        <Alert
          type="info"
          showIcon
          message="本次仅独立核验会话登记、批准范围、实际时段及所提交材料。外部录像真实性须以院内实际核对证据为依据。"
        />
      )}
      <Form.Item
        name="reason"
        label={
          action === 'apply_master' && kind === 'identity'
            ? '身份核实与纠正依据'
            : action === 'revoke'
              ? '本次撤销原因'
              : '本次操作说明'
        }
        rules={required('本次实际操作依据')}
      >
        <Input.TextArea rows={3} maxLength={2000} showCount placeholder="填写本次对象、版本和处理依据" />
      </Form.Item>
      {actualEvidenceActions.has(action) && (
        <Form.Item
          name="evidence_reference"
          label="已上传的实际证据编号"
          rules={required('已上传的实际证据编号')}
        >
          <Input maxLength={300} placeholder="须与当前记录已上传的实际 PDF 材料一致" />
        </Form.Item>
      )}
      {actualEvidenceActions.has(action) && (
        <Typography.Text type="secondary">
          登记证据后仍需独立复核；未通过项或待核实结果不能标记为完成。
        </Typography.Text>
      )}
    </Space>
  );
}

export default AdminActionFields;
