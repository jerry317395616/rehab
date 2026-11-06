import type { FormInstance } from 'antd';
import { Alert, App, Card, Checkbox, Form, Input, Select, Typography } from 'antd';
import dayjs from 'dayjs';
import { useState } from 'react';
import { api } from '../services/api';
import type { Row } from '../services/types';
import {
  CenterColumns,
  CenterContext,
  CenterFooter,
  CenterIdentity,
  CenterNotice,
  CenterTable,
  CenterTools,
} from './DocumentCenterParts';
import { docType, docTypes } from './DocumentParts';
import {
  Button,
  C,
  type ClinicalContext,
  ClinicalDate,
  required,
  StaffPicker,
  stamp,
  t,
  useClinical,
  useRemote,
} from './shared';

const valid = (v: ClinicalContext) =>
  !!v.patient && !!v.encounter && v.encounter !== 'current' && !!v.episode;
function ActivitySource({
  patient,
  encounter,
  episode,
  value,
  onChange,
  id,
}: ClinicalContext & { value?: Row; onChange?: (v?: Row) => void; id?: string }) {
  const source = useRemote(
    () =>
      patient && encounter
        ? C<Row[]>('source_options', { patient, encounter, episode })
        : Promise.resolve([]),
    [patient, encounter, episode],
  );
  return (
    <>
      <Select
        id={id}
        showSearch
        optionFilterProp="label"
        value={value ? `${value.doctype}|${value.name}` : undefined}
        loading={source.busy}
        placeholder="选择本次就诊的真实医嘱或治疗任务"
        options={(source.data || []).filter((r) =>
          ['Rehab Order', 'Rehab Treatment Task'].includes(r.doctype),
        )}
        onChange={(key) => {
          const row = source.data?.find((r) => r.value === key);
          onChange?.(row ? { doctype: row.doctype, name: row.name } : undefined);
        }}
      />
      {source.error && <Alert type="error" title={source.error} />}
    </>
  );
}
export function CenterNew({
  ctx,
  identity,
  templates,
  choices,
  summarySource,
  changeContext,
  openEditor,
  openSource,
}: {
  ctx: ClinicalContext;
  identity: Row;
  templates: Row;
  choices: Row;
  summarySource?: Row;
  changeContext: (ctx: ClinicalContext) => void;
  openEditor: (kind: string, name?: string, template?: string) => void;
  openSource: (r: Row) => void;
}) {
  const c = useClinical();
  const [kind, setKind] = useState('Communication');
  const [template, setTemplate] = useState<string>();
  const taskSelection = (menu: string) =>
    c.go(
      `${menu}?p=${encodeURIComponent(ctx.patient)}&enc=${encodeURIComponent(ctx.encounter)}&ep=${encodeURIComponent(ctx.episode)}`,
    );
  const open = (nextKind: string) => {
    if (nextKind === 'Consent' || nextKind === 'Communication')
      openEditor(nextKind, '', nextKind === 'Consent' ? template : '');
    else if (nextKind === 'Assessment') taskSelection('/03/01');
    else if (nextKind === 'Execution') taskSelection('/04/03');
    else if (nextKind === 'Summary' && summarySource) openSource(summarySource);
  };
  return (
    <>
      <CenterNotice>同一来源已有有效文书时打开原记录；切换患者清除前一上下文。</CenterNotice>
      {!valid(ctx) && (
        <Card title="选择患者与本次就诊">
          <CenterContext value={ctx} onChange={changeContext} />
        </Card>
      )}
      <CenterColumns
        left={
          <Card title="本次填写">
            <div className="document-center-info">
              <div>
                <span>患者 / 就诊</span>
                {identity.patient_name || ctx.patient || '尚未选择'} · {ctx.encounter || '尚未选择'}
              </div>
              <div>
                <span>疗程</span>
                {ctx.episode || '尚未选择'}
              </div>
            </div>
            <div className="document-center-form-grid">
              <label htmlFor="document-center-new-type">
                文书类型
                <Select
                  id="document-center-new-type"
                  aria-label="新建文书类型"
                  value={kind}
                  style={{ width: '100%', marginTop: 8 }}
                  options={docTypes}
                  onChange={setKind}
                />
              </label>
              <label htmlFor="document-center-new-template">
                已发布模板
                <Select
                  id="document-center-new-template"
                  aria-label="新建文书模板"
                  value={template}
                  disabled={kind !== 'Consent'}
                  placeholder={kind === 'Consent' ? '选择已发布模板' : '依当前业务来源'}
                  style={{ width: '100%', marginTop: 8 }}
                  options={(templates.data || []).map((r: Row) => ({
                    value: r.template.name,
                    label: `${r.template.title} V${r.template.version}`,
                  }))}
                  onChange={setTemplate}
                />
              </label>
            </div>
          </Card>
        }
        right={
          <Card title="业务来源" extra={<CenterTools reload={choices.reload} />}>
            <CenterTable
              rows={[
                {
                  name: 'communication',
                  type: 'Communication',
                  source: '沟通记录',
                  creation: '新建沟通草稿',
                },
                {
                  name: 'consent',
                  type: 'Consent',
                  source: templates.data?.length ? `${templates.data.length} 个已发布模板` : '暂无可用模板',
                  creation: '关联具体活动',
                },
                {
                  name: 'assessment',
                  type: 'Assessment',
                  source: '原评估任务',
                  creation: '打开授权任务选择',
                },
                {
                  name: 'summary',
                  type: 'Summary',
                  source: '当前疗程小结',
                  creation: summarySource ? '打开唯一源小结' : '末期条件未满足',
                },
              ]}
              columns={[
                { title: '文书类型', render: (_: any, r: Row) => docType(r.type) },
                { title: '模板或来源', dataIndex: 'source' },
                {
                  title: '创建方式',
                  render: (_: any, r: Row) =>
                    ['Assessment', 'Summary'].includes(r.type) ? (
                      <Button
                        type="link"
                        disabled={!valid(ctx) || (r.type === 'Summary' && !summarySource)}
                        onClick={() => open(r.type)}
                      >
                        {r.creation}
                      </Button>
                    ) : (
                      r.creation
                    ),
                },
              ]}
            />
          </Card>
        }
      />
      <CenterFooter>
        <Button
          type="primary"
          disabled={!valid(ctx) || (kind === 'Summary' && !summarySource)}
          onClick={() => open(kind)}
        >
          {kind === 'Communication' ? '创建沟通记录' : kind === 'Consent' ? '创建知情同意书' : '打开唯一来源'}
        </Button>
        <Button disabled={!valid(ctx)} onClick={() => openEditor('Consent', '', template)}>
          知情同意书
        </Button>
        <Button
          disabled={!valid(ctx)}
          onClick={() =>
            c.go(
              `/03/01?p=${encodeURIComponent(ctx.patient)}&enc=${encodeURIComponent(ctx.encounter)}&ep=${encodeURIComponent(ctx.episode)}`,
            )
          }
        >
          评估任务
        </Button>
        <Button
          disabled={!valid(ctx)}
          onClick={() =>
            c.go(
              `/04/03?p=${encodeURIComponent(ctx.patient)}&enc=${encodeURIComponent(ctx.encounter)}&ep=${encodeURIComponent(ctx.episode)}`,
            )
          }
        >
          治疗任务
        </Button>
        <Button disabled={!summarySource} onClick={() => summarySource && openSource(summarySource)}>
          康复小结
        </Button>
      </CenterFooter>
    </>
  );
}
export function CenterEditor({
  kind,
  form,
  current,
  identity,
  ctx,
  templates,
  locked,
  changeContext,
  save,
  cancel,
}: {
  kind: string;
  form: FormInstance;
  current?: Row;
  identity: Row;
  ctx: ClinicalContext;
  templates: Row;
  locked: boolean;
  changeContext: (ctx: ClinicalContext) => void;
  save: (next: 'draft' | 'submit') => Promise<void>;
  cancel: () => void;
}) {
  const c = useClinical();
  const { message } = App.useApp();
  const templateKey = Form.useWatch('template', form);
  const template = templates.data?.find((r: Row) => r.template.name === templateKey);
  const activity = Form.useWatch('activity_source', form);
  const occurred = Form.useWatch('occurred_at', form);
  const consent = kind === 'Consent';
  const selectedMedicalTemplate = Form.useWatch('medical_template', form);
  const frozenTemplate = current?.content?.medical_template_snapshot;
  const medicalTemplates = useRemote(
    () =>
      !consent && !current && valid(ctx)
        ? api<{ value: string; label: string }[]>('medical_templates.document_options', ctx)
        : Promise.resolve([]),
    [consent, current?.name, ctx.patient, ctx.encounter, ctx.episode],
  );
  const [applying, setApplying] = useState(false);
  const applyTemplate = async () => {
    setApplying(true);
    try {
      const result = await api<{ rendered: string }>('medical_templates.document_options', {
        ...ctx,
        template: selectedMedicalTemplate,
      });
      if (form.getFieldValue('medical_template') === selectedMedicalTemplate) {
        form.setFieldValue('body', result.rendered);
        form.setFieldValue('medical_template_applied', selectedMedicalTemplate);
        c.setDirty(true);
      }
    } catch (error) {
      message.error((error as Error).message);
    } finally {
      setApplying(false);
    }
  };
  const [sourceEditing, setSourceEditing] = useState(false);
  const saveForm = async (next: 'draft' | 'submit') => {
    if (consent && ['activity_source', 'activity', 'template'].some((key) => !form.getFieldValue(key)))
      setSourceEditing(true);
    await save(next);
  };
  return (
    <>
      <CenterNotice>
        {consent
          ? '保存告知不等于患者已签；代理签署须独立核验身份和依据。'
          : '真实沟通与录入时间分开保留；保存草稿不会完成复评任务。'}
      </CenterNotice>
      {!valid(ctx) && (
        <Card title="选择患者与本次就诊">
          <CenterContext value={ctx} onChange={changeContext} />
        </Card>
      )}
      <Form
        form={form}
        layout="vertical"
        onValuesChange={() => c.setDirty(true)}
        onFieldsChange={(changed) => {
          if (
            consent &&
            changed.some(
              (field) =>
                field.errors?.length &&
                ['activity_source', 'activity', 'template'].includes(String(field.name[0])),
            )
          )
            setSourceEditing(true);
        }}
        disabled={!valid(ctx) || locked}
      >
        <CenterColumns
          left={
            <Card title="本次填写">
              <div className="document-center-form-grid">
                <Form.Item
                  name="occurred_at"
                  label={consent ? '实际告知时间' : '实际沟通时间'}
                  rules={required}
                >
                  <ClinicalDate time />
                </Form.Item>
                {consent ? (
                  <Form.Item name="participants" label="告知对象及参与人" rules={required}>
                    <Input />
                  </Form.Item>
                ) : (
                  <Form.Item name="communication_target" label="沟通对象" rules={required}>
                    <Select
                      options={['患者本人', '家属', '合法代理人', '其他实际参与人'].map((value) => ({
                        value,
                        label: value,
                      }))}
                    />
                  </Form.Item>
                )}
              </div>
              {consent ? (
                <>
                  <Form.Item name="notice" label="目的与实施安排" rules={required}>
                    <Input.TextArea rows={2} />
                  </Form.Item>
                  <Form.Item name="risks" label="风险与替代安排" rules={required}>
                    <Input.TextArea rows={2} />
                  </Form.Item>
                  <Form.Item name="response" label="患者提问及答复" rules={required}>
                    <Input.TextArea rows={2} />
                  </Form.Item>
                  <div className="document-center-form-check">
                    <span>本人核对</span>
                    <Form.Item
                      name="read_confirmed"
                      valuePropName="checked"
                      rules={[
                        {
                          validator: async (_, value) => {
                            if (!value) throw new Error('请核对本次活动及真实告知记录。');
                          },
                        },
                      ]}
                    >
                      <Checkbox>已核对本次活动及真实告知记录</Checkbox>
                    </Form.Item>
                  </div>
                </>
              ) : (
                <>
                  {!current && (
                    <>
                      <Form.Item name="medical_template" label="病历模板">
                        <Select
                          allowClear
                          showSearch={{ optionFilterProp: 'label' }}
                          loading={medicalTemplates.busy}
                          options={medicalTemplates.data || []}
                          placeholder="可选个人模板或已审核科室模板"
                        />
                      </Form.Item>
                      <Button
                        disabled={!selectedMedicalTemplate || locked || !valid(ctx)}
                        loading={applying}
                        onClick={applyTemplate}
                      >
                        填入模板正文
                      </Button>
                      {medicalTemplates.error && <Alert type="error" title={medicalTemplates.error} />}
                    </>
                  )}
                  {frozenTemplate && (
                    <Alert
                      type="info"
                      title={`生成模板 ${frozenTemplate.title} V${frozenTemplate.revision}`}
                    />
                  )}
                  <div className="document-center-form-grid">
                    <Form.Item name="participants" label="实际参与人" rules={required}>
                      <Input />
                    </Form.Item>
                  </div>
                  <Form.Item name="body" label="沟通内容" rules={required}>
                    <Input.TextArea rows={2} />
                  </Form.Item>
                  <Form.Item name="response" label="反馈与后续" rules={required}>
                    <Input.TextArea rows={2} />
                  </Form.Item>
                  <div className="document-center-info">
                    <div>
                      <span>录入时间</span>
                      {current?.creation ? stamp(current.creation) : '首次保存时由系统记录'}
                    </div>
                  </div>
                </>
              )}
              {occurred && dayjs().diff(dayjs(occurred), 'hour') >= 24 && (
                <Form.Item name="late_reason" label="补记原因与依据" rules={required}>
                  <Input.TextArea rows={2} />
                </Form.Item>
              )}
            </Card>
          }
          right={
            consent ? (
              <Card
                title="活动与模板"
                extra={<CenterTools reload={templates.reload} settings={() => setSourceEditing(true)} />}
              >
                <div hidden={!sourceEditing}>
                  <Form.Item name="activity_source" label="具体活动" rules={required}>
                    <ActivitySource {...ctx} />
                  </Form.Item>
                  <Form.Item name="activity" label="活动与实施说明" rules={required}>
                    <Input />
                  </Form.Item>
                  <Form.Item name="template" label="告知模板" rules={required}>
                    <Select
                      loading={templates.busy}
                      placeholder="选择本机构已发布模板"
                      options={(templates.data || []).map((r: Row) => ({
                        value: r.template.name,
                        label: `${r.template.title} V${r.template.version}`,
                      }))}
                      onChange={(value) => {
                        const row = templates.data?.find((r: Row) => r.template.name === value);
                        form.setFieldsValue({
                          template_version: row ? String(row.template.version) : '',
                          read_confirmed: false,
                        });
                      }}
                    />
                  </Form.Item>
                  <Form.Item name="template_version" hidden>
                    <Input />
                  </Form.Item>
                  <Button
                    disabled={locked || !valid(ctx)}
                    onClick={async () => {
                      try {
                        await form.validateFields(['activity_source', 'activity', 'template']);
                        setSourceEditing(false);
                      } catch {
                        /* Field errors stay beside the corresponding source controls. */
                      }
                    }}
                  >
                    完成选择
                  </Button>
                </div>
                <CenterTable
                  rows={[
                    {
                      name: 'activity',
                      item: '具体活动',
                      content: activity?.name || '尚未选择',
                      status: activity ? '已选择' : '待关联',
                    },
                    {
                      name: 'template',
                      item: '告知模板',
                      content: template
                        ? `${template.template.title} V${template.template.version}`
                        : '尚未选择',
                      status: template ? '已发布' : '待选择',
                    },
                    { name: 'patient', item: '患者签名', content: '尚未采集', status: '草稿' },
                  ]}
                  columns={[
                    { title: '核对项目', dataIndex: 'item' },
                    { title: '内容', dataIndex: 'content' },
                    {
                      title: '状态',
                      dataIndex: 'status',
                      render: (value: string, row: Row) =>
                        row.name === 'patient' ? (
                          value
                        ) : (
                          <Button
                            type="link"
                            disabled={locked || !valid(ctx)}
                            onClick={() => setSourceEditing(true)}
                          >
                            {row.name === 'activity' && !activity
                              ? '选择活动'
                              : row.name === 'template' && !template
                                ? '选择模板'
                                : value}
                          </Button>
                        ),
                    },
                  ]}
                />
                {template && sourceEditing && (
                  <Typography.Paragraph className="document-center-template">
                    {template.content?.body || template.content?.content}
                  </Typography.Paragraph>
                )}
                {templates.error && <Alert type="error" title={templates.error} />}
              </Card>
            ) : (
              <Card title="后续事项">
                <CenterTable
                  rows={[
                    ...(current?.followup_rows || []),
                    {
                      name: 'current',
                      item: '当前沟通',
                      record: identity.patient_name || ctx.patient,
                      status: current?.status || 'Draft',
                    },
                    {
                      name: 'signature',
                      item: '正式签署',
                      record: current?.author_name || '本次实际作者',
                      status: current?.signature_status || '未发起',
                    },
                  ]}
                  columns={[
                    { title: '事项', dataIndex: 'item' },
                    { title: '关联记录', dataIndex: 'record' },
                    { title: '状态', dataIndex: 'status', render: t },
                  ]}
                />
                {current?.followup_message && (
                  <Typography.Paragraph type="secondary">{current.followup_message}</Typography.Paragraph>
                )}
              </Card>
            )
          }
        />
      </Form>
      <CenterFooter>
        <Button type="primary" disabled={locked || !valid(ctx)} onClick={() => saveForm('submit')}>
          {consent ? '预览并签署' : '保存并待签'}
        </Button>
        <Button disabled={locked || !valid(ctx)} onClick={() => saveForm('draft')}>
          保存草稿
        </Button>
        <Button disabled={locked} onClick={cancel}>
          取消
        </Button>
      </CenterFooter>
    </>
  );
}
export function CenterResponsibilities({
  current,
  kind,
  form,
  source,
}: {
  current: Row;
  kind: string;
  form: FormInstance;
  source: boolean;
}) {
  const c = useClinical();
  return (
    <>
      <CenterIdentity compact record={current} />
      <Form form={form} layout="vertical" onValuesChange={() => c.setDirty(true)}>
        <Form.List
          name="signers"
          rules={[
            {
              validator: async (_, value) => {
                if (!value?.length) throw new Error('至少指定一位医护责任签署人');
              },
            },
          ]}
        >
          {(fields, { add, remove }, { errors }) => (
            <>
              <CenterTable
                rows={fields}
                rowKey="key"
                columns={[
                  {
                    title: '本人责任签署人',
                    render: (_: any, field: Row) => (
                      <Form.Item name={[field.name, 'user']} rules={required}>
                        <StaffPicker company={current.company || ''} disabled={source} />
                      </Form.Item>
                    ),
                  },
                  {
                    title: '岗位责任',
                    render: (_: any, field: Row) => (
                      <Form.Item name={[field.name, 'role']} rules={required}>
                        <Select
                          disabled={source}
                          options={Object.entries({
                            Clinician: '临床责任人',
                            Physician: '康复医师',
                            Therapist: '治疗师',
                            Nurse: '护士',
                            Reviewer: '复核医师',
                          }).map(([value, label]) => ({ value, label }))}
                        />
                      </Form.Item>
                    ),
                  },
                  {
                    title: '',
                    render: (_: any, field: Row) => (
                      <Button disabled={source} onClick={() => remove(field.name)}>
                        移除
                      </Button>
                    ),
                  },
                ]}
              />
              <Form.ErrorList errors={errors} />
              {!source && <Button onClick={() => add({ role: 'Clinician' })}>添加责任人</Button>}
            </>
          )}
        </Form.List>
        <Form.Item name="patient_required" valuePropName="checked">
          <Checkbox disabled={kind === 'Consent' || source}>本版本须患者本人或合法代理确认</Checkbox>
        </Form.Item>
        <Form.Item
          name="confirmed"
          valuePropName="checked"
          rules={[
            {
              validator: async (_, value) => {
                if (!value) throw new Error('请主动核对当前正文与责任人');
              },
            },
          ]}
        >
          <Checkbox>已核对正文、患者、来源及签署责任，提交当前版本</Checkbox>
        </Form.Item>
      </Form>
    </>
  );
}
