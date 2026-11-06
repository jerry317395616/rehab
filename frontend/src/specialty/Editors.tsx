import { PlusOutlined, SearchOutlined } from '@ant-design/icons';
import { ProTable } from '@ant-design/pro-components';
import { Alert, Button, Checkbox, DatePicker, Form, Input, InputNumber, Modal, Select, Space, Tag, Tree, Typography } from 'antd';
import type { FormInstance } from 'antd';
import dayjs from 'dayjs';
import { useEffect, useState } from 'react';
import { api } from '../services/api';
import type { Row } from '../services/types';
import { Badge, Panel } from './Parts';
import { choices } from './runtime';

export const isoDate = (value: any) => value?.format('YYYY-MM-DD HH:mm:ss.SSS');
const values = (items: string[]) => items.map((value) => ({ value, label: value }));
const rules = [{ required: true, message: '请填写此项' }];
const outcome = [
  { value: 'Passed', label: '已通过' }, { value: 'Blocked', label: '阻断' }, { value: 'Unknown', label: '尚未核验' },
];

export function FileInput({ value, onChange, accept }: { value?: File; onChange?: (file?: File) => void; accept?: string }) {
  return <label className="sp-upload"><input type="file" accept={accept} onChange={(event) => onChange?.(event.target.files?.[0])} />
    {value?.name && <Tag>{value.name}</Tag>}</label>;
}

export async function fileBytes(file: File): Promise<string> {
  if (!(file instanceof File) || file.size > 2_000_000) throw new Error('请选择不超过 2 MB 的证据文件。');
  const bytes = new Uint8Array(await file.arrayBuffer());
  let raw = '';
  for (let start = 0; start < bytes.length; start += 8192) raw += String.fromCharCode(...bytes.subarray(start, start + 8192));
  return btoa(raw);
}

export async function downloadResearch(name: string) {
  const token = document.querySelector<HTMLMetaElement>('meta[name="frappe-csrf-token"]')?.content || '';
  const reply = await fetch('/api/method/rehab.specialty_v14_api.download', {
    method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': token },
    body: JSON.stringify({ name }),
  });
  if (!reply.ok || !reply.headers.get('Content-Type')?.includes('zip')) throw new Error('请核对本次批准范围、同意状态和使用期限。');
  const url = URL.createObjectURL(await reply.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = '科研编码数据包.zip';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function confirmedPoints(task: Row): Row[] {
  const selection = task.records?.find((item: Row) => item.kind === 'TCMPoints')?.content;
  return selection?.order_digest && selection.order_digest === task.order?.digest ? selection.points || [] : [];
}

const pointSide: Record<string, string> = { Left: '左侧', Right: '右侧', Midline: '中线' };

export function PointPicker({ task, ear, form, onChange }: {
  task: Row; ear: boolean; form: FormInstance<Row>; onChange: () => void;
}) {
  const [query, setQuery] = useState('');
  const [section, setSection] = useState(ear ? 'Ear' : 'Body');
  const [dictionary, setDictionary] = useState<Row>({});
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const selected = (Form.useWatch('point_choices', { form, preserve: true }) || []) as string[];
  const submitted = task.tcm?.record?.status === 'Submitted';
  useEffect(() => setSection(ear ? 'Ear' : 'Body'), [ear]);
  useEffect(() => {
    if (!task.task) return;
    let stopped = false;
    setLoading(true);
    const timer = window.setTimeout(() => {
      void api<Row>('specialty_v14_api.points', { task: task.task, kind: section, search: query }, true)
        .then((data) => { if (!stopped) { setDictionary(data); setError(''); } })
        .catch((error) => { if (!stopped) { setDictionary({}); setError(error.message); } })
        .finally(() => { if (!stopped) setLoading(false); });
    }, 200);
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [task.task, section, query]);
  const rows = (dictionary.entries || []).flatMap((point: Row) => (dictionary.sides || [])
    .filter((item: Row) => item.point === point.name).map((item: Row) => {
      const key = JSON.stringify([point.name, item.side]);
      return { name: key, code: point.standard_code, title: point.entry_name, version: point.source_version,
        side: pointSide[item.side] };
    }));
  return <div className="sp-points">
    <Panel title="字典分类"><Input prefix={<SearchOutlined />} placeholder="穴位名称 / 编码" value={query}
      onChange={(event) => setQuery(event.target.value)} />
      <Tree selectedKeys={[section]} defaultExpandAll treeData={[{ title: '已审核穴位字典', key: 'root',
        children: [{ title: '体穴', key: 'Body' }, { title: '耳穴', key: 'Ear' }] }]}
        onSelect={([key]) => { if (key === 'Body' || key === 'Ear') setSection(key); }} />
      <div className="sp-caption">仅显示本次已签处方所含穴位与侧别。</div></Panel>
    <Panel title="当前处方允许的穴位与侧别" extra={<Tag color="blue">处方范围内</Tag>}>
      {error && <Alert message={error} type="error" />}
      <ProTable
        rowKey="name"
        search={false}
        options={false}
        loading={loading}
        pagination={{ defaultPageSize: 20, hideOnSinglePage: true }}
        dataSource={loading ? [] : rows}
        columns={[
          { title: '编码', dataIndex: 'code' },
          { title: '穴位名称', dataIndex: 'title' },
          { title: '来源版本', dataIndex: 'version' },
          { title: '侧别', dataIndex: 'side' },
        ]}
        rowSelection={{
          selectedRowKeys: selected,
          preserveSelectedRowKeys: true,
          getCheckboxProps: () => ({ disabled: submitted }),
          onChange: (keys) => { form.setFieldValue('point_choices', keys); onChange(); },
        }}
        tableAlertRender={false}
      />
      <Typography.Text type="secondary">已选择 {selected.length} 项</Typography.Text>
    </Panel>
  </div>;
}

export function NativeTCMFields({ task, form, onChange }: {
  task: Row; form: FormInstance<Row>; onChange: () => void;
}) {
  const native = task.tcm;
  if (!native?.schema) return null;
  const pointFields = native.schema.fields.filter((field: Row) => field.type === 'Acupoints');
  const checked = confirmedPoints(task);
  const choices = [...new Map<string, Row>(checked.map((row) => [row.point, row.source]))].map(([value, source]) => {
    const entries = checked.filter((row) => row.point === value);
    const { standard_code, entry_name } = source;
    return { value, label: `${standard_code} · ${entry_name} · ${entries.map((row) => pointSide[row.side]).join('／')}` };
  });
  const submitted = native.record?.status === 'Submitted';
  return <div className="sp-fields sp-field-group">
    {native.tcm?.category_name && <Tag color="processing">{native.tcm.category_name}</Tag>}
    {native.schema.fields.map((field: Row) => {
    const name = ['answers', String(field.key)];
    const title = field.label || field.key;
    let input;
    if (field.type === 'Acupoints') {
      input = <Select mode="multiple" options={choices} disabled={submitted} showSearch={{ optionFilterProp: 'label' }} />;
    } else if (field.type === 'Check') {
      input = <Select disabled={submitted} options={[{ value: 1, label: '是' }, { value: 0, label: '否' }]} />;
    } else if (['Number','Float','Integer','Int'].includes(field.type)) input = <InputNumber disabled={submitted} style={{ width: '100%' }} />;
    else if (['Select','Choice'].includes(field.type)) {
      const options = Array.isArray(field.options) ? field.options : String(field.options || '').split('\n').filter(Boolean);
      input = <Select disabled={submitted} options={values(options)} />;
    } else if (['LongText','Textarea','Text Area'].includes(field.type)) input = <Input.TextArea disabled={submitted} rows={3} />;
    else input = <Input disabled={submitted} />;
    const canFill = field.type === 'Acupoints' && pointFields.length === 1 && choices.length > 0 && !submitted;
    return <Form.Item key={field.key} label={title} name={name}
      extra={canFill ? <Button type="link" onClick={() => {
        form.setFieldsValue({ answers: { [field.key]: choices.map((option) => option.value) } });
        onChange();
      }}>带入已核对穴位</Button> : undefined}
      initialValue={native.answers?.[field.key]}>{input}</Form.Item>;
  })}</div>;
}

export function TcmEvaluationFields({ task, form }: { task: Row; form: FormInstance<Row> }) {
  const courseKey = Form.useWatch('course', form);
  const nodeKey = Form.useWatch('node', form);
  const method = Form.useWatch(['observations', 'pain', 'method'], form);
  const courses: Row[] = task.tcm_courses || [];
  const course = courses.find((entry) => entry.course.name === courseKey);
  const node = (course?.nodes || []).find((entry: Row) => entry.node_key === nodeKey);
  const fill = (key?: string) => {
    const draft = course?.evaluations.find((entry: Row) => entry.node_key === key)?.draft;
    const local = (task.records || []).find((entry: Row) => {
      const source = entry.content?.evaluation?.evaluation;
      return source?.care_course === courseKey && source?.node_key === key;
    });
    form.setFieldValue('observations', draft?.observations || { vitals: {}, pain: {} });
    form.setFieldsValue({ occurred_at: draft?.evaluation?.observed_at ? dayjs(draft.evaluation.observed_at) : null,
      assessment: draft?.evaluation?.assessment_task ?? null, conclusion: draft?.evaluation?.clinical_summary ?? '',
      adverse_event: draft?.evaluation?.adverse_event ?? null, adverse_notes: draft?.evaluation?.adverse_notes ?? '',
      feedback: local?.content?.feedback ?? '', next_step: local?.content?.next_step ?? '' });
  };
  return <div className="sp-fields sp-field-group">
    <Form.Item label="原中医疗程" name="course" rules={rules}><Select
      options={courses.map((entry) => ({ value: entry.course.name, label: entry.course.name }))}
      onChange={() => { form.setFieldValue('node', undefined); fill(); }} /></Form.Item>
    <Form.Item label="评价节点" name="node" rules={rules}><Select
      options={(course?.nodes || []).map((entry: Row) => ({ value: entry.node_key, label: entry.node_label,
        disabled: !course?.node_states[entry.node_key]?.can_evaluate || !course?.node_states[entry.node_key]?.ready }))}
      onChange={fill} /></Form.Item>
    {node && <>
      <Form.Item label="实际观察时间" name="occurred_at"><DatePicker showTime format="YYYY-MM-DD HH:mm:ss" /></Form.Item>
      <Form.Item label="量表来源" name="assessment"><Input placeholder={node.assessment_template || '原已归档评估编号'} /></Form.Item>
      {Object.entries(task.tcm_vitals || {}).map(([key, title]) => <Form.Item key={key}
        name={['observations', 'vitals', key]} label={String(title)}><InputNumber /></Form.Item>)}
      <Form.Item label="疼痛评估方法" name={['observations', 'pain', 'method']}><Select allowClear options={[
        { value: 'NRS', label: 'NRS' }, { value: 'Other', label: '其他院内方法' }, { value: 'Unable', label: '无法评估' },
      ]} /></Form.Item>
      {method === 'NRS' && <Form.Item label="NRS 实际评分" name={['observations', 'pain', 'score']} preserve={false}>
        <InputNumber min={0} max={10} precision={0} /></Form.Item>}
      {method && <Form.Item label="评估说明" name={['observations', 'pain', 'description']} preserve={false}><Input /></Form.Item>}
      <Form.Item label="患者反馈" name="feedback"><Input.TextArea rows={2} /></Form.Item>
      <Form.Item label="医师评价" name="conclusion"><Input.TextArea rows={3} /></Form.Item>
      <Form.Item label="不良事件" name="adverse_event"><Select options={[
        { value: 'No', label: '未发现' }, { value: 'Yes', label: '已发现' },
      ]} /></Form.Item>
      <Form.Item label="不良事件与处置" name="adverse_notes"><Input /></Form.Item>
      <Form.Item label="后续意见" name="next_step"><Input /></Form.Item>
    </>}
  </div>;
}

export function InlineRequirements({ state, options, form, project }: { state: string; options: Row; form: FormInstance<Row>; project?: Row }) {
  const rule = Form.useWatch('rule', form);
  const screening = (options.configuration || []).find((item: Row) => item.name === rule);
  if (state === '0502' || state === '0503') return <div className="sp-fields sp-field-group">
    {(screening?.content?.items || []).map((item: string) => <Form.Item name={['results', item]} label={item} rules={rules} key={item}>
      <Select options={outcome} /></Form.Item>)}
  </div>;
  if (state === '0402') return <div className="sp-fields sp-field-group">
    {Object.entries({ frailty: '衰弱', fall: '跌倒', sarcopenia: '肌少症', nutrition: '营养', cognition: '认知', pain: '疼痛' })
      .map(([id, title]) => <Form.Item key={id} name={['assignees', id]} label={`${title} · 指定执行人账号`} rules={rules}><Input /></Form.Item>)}
  </div>;
  if (state === '0602') return <div className="sp-field-group">
    <Form.List name="project_members" initialValue={Object.entries(project?.content?.members || {}).flatMap(([user, roles]) =>
      (roles as string[]).map((role) => ({ user, role })))}>
      {(fields, { add, remove }) => <><strong>项目人员及职责</strong>
        {fields.map((field) => <Space key={field.key} align="baseline" wrap>
          <Form.Item name={[field.name, 'user']} rules={rules}><Input placeholder="院内账号" /></Form.Item>
          <Form.Item name={[field.name, 'role']} rules={rules}><Select style={{ width: 142 }} options={[
            { value: 'operator', label: '研究办理' }, { value: 'reviewer', label: '独立专业审核' },
            { value: 'technician', label: '独立技术核验' }, { value: 'custodian', label: '同意证据管理' },
          ]} /></Form.Item>
          <Button type="link" onClick={() => remove(field.name)}>移除</Button></Space>)}
        <Button type="dashed" icon={<PlusOutlined />} onClick={() => add()}>添加项目成员</Button></>}
    </Form.List>
  </div>;
  if (state === '0612') return <Form.Item className="sp-field-group" name="fields" label="申请文件范围" rules={rules}>
    <Checkbox.Group options={[{ label: '原始信号', value: 'signal' }, { label: '事件标记', value: 'events' },
      { label: '质量标记', value: 'quality' }, { label: '分析报告', value: 'analysis' }]} />
  </Form.Item>;
  return null;
}

export function SceneCards({ options, form }: { options: Row; form: FormInstance<Row> }) {
  const selected = Form.useWatch('scene', form);
  return <div className="sp-scenes">{(options.configuration || []).filter((row: Row) => row.kind === 'VRScene').map((row: Row) =>
    <button type="button" key={row.name} aria-pressed={selected === row.name}
      onClick={() => form.setFieldValue('scene', row.name)}>
      <div className="sp-scene-mark">▦</div><div><Badge value={row.status} /><h3>{row.title}</h3>
        <small>{row.content.version}　{row.content.conditions}</small></div>
    </button>)}</div>;
}

export type DialogSpec = { title: string; fields: Record<string, { title: string; type?: string; items?: Row[]; required?: boolean }>;
  initial?: Row; submit: (value: Row) => Promise<void> };
export function WorkflowDialog({ spec, close }: { spec?: DialogSpec; close: () => void }) {
  const [form] = Form.useForm<Row>();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    form.resetFields();
    if (spec) form.setFieldsValue(spec.initial || {});
    setError('');
  }, [spec, form]);
  return <Modal open={Boolean(spec)} title={spec?.title} onCancel={saving ? undefined : close} okText="确认办理"
    cancelText="取消" confirmLoading={saving} onOk={async () => {
      if (!spec) return;
      try {
        const value = await form.validateFields();
        setSaving(true);
        await spec.submit(value);
        close();
      } catch (failure) {
        if (failure instanceof Error) setError(failure.message);
      } finally { setSaving(false); }
    }}>
    {error && <Alert showIcon type="error" message={error} />}
    <Form form={form} layout="vertical" disabled={saving}>
      {Object.entries(spec?.fields || {}).map(([key, field]) =>
        <Form.Item key={key} label={field.title} name={key} rules={field.required === false ? [] : rules}
          valuePropName={field.type === 'check' ? 'checked' : 'value'}
          normalize={field.type === 'date' ? isoDate : undefined}
          getValueProps={field.type === 'date' ? (value) => ({ value: value ? dayjs(value) : null }) : undefined}>
          {field.type === 'file' ? <FileInput /> : field.type === 'check' ? <Checkbox>已核对本人及本次办理范围</Checkbox>
            : field.type === 'date' ? <DatePicker showTime style={{ width: '100%' }} />
              : field.type === 'select' || field.type === 'multiple' ? <Select mode={field.type === 'multiple' ? 'multiple' : undefined}
                showSearch optionFilterProp="label" options={(field.items || []).map((item) => ({ label: item.label, value: item.value }))} />
                : field.type === 'number' ? <InputNumber style={{ width: '100%' }} />
                  : field.type === 'textarea' ? <Input.TextArea rows={4} /> : <Input />}
        </Form.Item>)}
    </Form>
  </Modal>;
}

export function configChoices(menu: string) {
  const config: Row = {
    '02': ['ClinicalConfiguration', 'DeviceConfiguration'], '03': ['ClinicalConfiguration', 'DeviceConfiguration'],
    '04': ['CGABundle'], '05': ['ClinicalConfiguration', 'DeviceConfiguration', 'VRScreeningRule', 'VRScene'],
    '06': ['DeviceConfiguration'],
  };
  return values(config[menu] || []);
}

export { choices };
