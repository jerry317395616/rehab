import {
  CalendarOutlined,
  FlagOutlined,
  FormOutlined,
  LinkOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Button,
  Empty,
  Form,
  Input,
  Select,
  Space,
  Table,
  Tag,
} from 'antd';
import { useEffect, useRef, useState } from 'react';
import { errorMessage } from '../ChargeCatalog/feedback';
import { get, post } from '../ChargeCatalog/service';
import { ClinicalSection } from '../PatientIntake/ClinicalSection';
import styles from '../PatientIntake/clinical.module.css';

type Activity = 'idle' | 'dirty' | 'saving';
type Props = {
  patient: string;
  encounterKey: string;
  onActivityChange?: (state: Activity) => void;
};
type Choice = { value: string; label: string };
type Episode = {
  name: string;
  title: string;
  status: string;
  starts_on?: string;
  ends_on?: string;
  indication?: string;
};
type Order = {
  name: string;
  modified: string;
  therapy: string;
  sessions: number;
  starts_on: string;
  ends_on: string;
  plans: string[];
  episode?: string;
};
type Goal = {
  name: string;
  title: string;
  episode: string;
  target: string;
  due_on: string;
};
type Workspace = {
  episodes: Episode[];
  orders: Order[];
  teams: Choice[];
  goals: Goal[];
  editable: boolean;
  can_read_plan: boolean;
  can_create_plan: boolean;
};
const api = 'patient_course_console';
const required = [{ required: true, message: '请填写此项' }];

function CourseView({ patient, encounterKey, onActivityChange }: Props) {
  const [data, setData] = useState<Workspace>();
  const [selected, setSelected] = useState('');
  const [mode, setMode] = useState<'create' | 'save_goal' | 'attach_order'>();
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [reports, setReports] = useState<Choice[]>();
  const request = useRef<{ key: string; id: string } | undefined>(undefined);
  const writing = useRef(false);
  const [form] = Form.useForm();
  const editTitle = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (mode) editTitle.current?.focus();
  }, [mode]);
  useEffect(() => {
    onActivityChange?.(busy ? 'saving' : dirty ? 'dirty' : 'idle');
  }, [onActivityChange, busy, dirty]);
  useEffect(() => {
    let current = true;
    setData(undefined);
    setError('');
    get<Workspace>(api, 'workspace', { patient, encounter_key: encounterKey })
      .then((value) => {
        if (!current) return;
        setData(value);
        setSelected((previous) =>
          value.episodes.some((e) => e.name === previous)
            ? previous
            : (
                value.episodes.find((e) => e.status === 'Active') ||
                value.episodes[0]
              )?.name || '',
        );
      })
      .catch((e) => {
        if (current) setError(errorMessage(e));
      });
    return () => {
      current = false;
    };
  }, [patient, encounterKey, version]);
  useEffect(() => {
    if (mode !== 'save_goal') return;
    let current = true;
    setReports(undefined);
    get<Choice[]>(api, 'baselines', { patient, encounter_key: encounterKey })
      .then((value) => {
        if (current) setReports(value);
      })
      .catch((e) => {
        if (current) setError(errorMessage(e));
      });
    return () => {
      current = false;
    };
  }, [mode, patient, encounterKey]);
  const episode = data?.episodes.find((e) => e.name === selected);
  function open(action: typeof mode) {
    setMode(action);
    form.resetFields();
    setError('');
    setNotice('');
    setDirty(false);
    request.current = undefined;
  }
  async function save(values: Record<string, string>) {
    if (!mode || !data || writing.current) return;
    writing.current = true;
    setBusy(true);
    setError('');
    try {
      const order = data.orders.find((o) => o.name === values.order);
      const fields =
        mode === 'create'
          ? values
          : mode === 'save_goal'
            ? { episode: selected, goal: values }
            : {
                episode: selected,
                order: order?.name,
                modified: order?.modified,
              };
      const payload = { patient, encounter_key: encounterKey, ...fields };
      const key = JSON.stringify([mode, payload]);
      if (request.current?.key !== key)
        request.current = { key, id: crypto.randomUUID() };
      const result = await post<{ name: string }>(api, mode, {
        ...payload,
        request: request.current.id,
      });
      if (mode === 'create') setSelected(result.name);
      open(undefined);
      setNotice(
        mode === 'create'
          ? '疗程已建立'
          : mode === 'save_goal'
            ? '康复目标已保存'
            : `医嘱已关联，治疗计划 ${result.name}`,
      );
      setVersion((v) => v + 1);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }
  const availableOrders = (data?.orders || []).filter(
    (o) =>
      data?.can_read_plan &&
      (data.can_create_plan || o.plans.length === 1) &&
      (!o.episode || (o.episode === selected && !o.plans.length)),
  );
  return (
    <div className={styles.workspace}>
      {error && <Alert showIcon type="error" title={error} />}
      {notice && <Alert showIcon type="success" title={notice} />}
      {!data &&
        (error ? (
          <Button onClick={() => setVersion((v) => v + 1)}>重新加载</Button>
        ) : (
          '正在加载疗程…'
        ))}
      {data && (
        <>
          <ClinicalSection
            icon={<CalendarOutlined />}
            title="本次就诊疗程"
            extra={
              episode ? (
                <Tag
                  color={episode.status === 'Active' ? 'processing' : 'default'}
                >
                  {episode.status === 'Active' ? '进行中' : '已结束'}
                </Tag>
              ) : undefined
            }
          >
            <div className={styles.tools}>
              <Select
                aria-label="康复疗程"
                style={{ width: 'min(100%, 320px)' }}
                placeholder="本次就诊暂无疗程"
                disabled={Boolean(mode)}
                value={selected || undefined}
                onChange={setSelected}
                options={data.episodes.map((e) => ({
                  value: e.name,
                  label: `${e.title} · ${e.status === 'Active' ? '进行中' : '已结束'}`,
                }))}
              />
              {!mode &&
                data.editable &&
                !data.episodes.some((e) => e.status === 'Active') && (
                  <Button type="primary" onClick={() => open('create')}>
                    建立疗程
                  </Button>
                )}
              {!mode && (
                <Button onClick={() => setVersion((v) => v + 1)}>刷新</Button>
              )}
            </div>
            {episode && (
              <div style={{ marginTop: 12 }}>
                {' '}
                <div>
                  计划日期　{episode.starts_on || '未登记'} 至{' '}
                  {episode.ends_on || '未登记'}
                </div>
                {episode.indication && (
                  <div>康复指征　{episode.indication}</div>
                )}
              </div>
            )}
            {!data.episodes.length && !mode && (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="本次就诊暂无康复疗程"
              />
            )}
          </ClinicalSection>
          {!data.editable && (
            <Alert
              showIcon
              type="info"
              title="本次就诊只能查阅。建立疗程或计划需要启用的本机构医师档案、康复医师岗位和可办理的就诊。"
            />
          )}
          {episode && (
            <>
              <ClinicalSection
                title="康复目标"
                icon={<FlagOutlined />}
                extra={
                  !mode &&
                  episode.status === 'Active' &&
                  data.editable && (
                    <Button onClick={() => open('save_goal')}>
                      填写康复目标
                    </Button>
                  )
                }
              >
                <Table<Goal>
                  scroll={{ x: 440 }}
                  size="small"
                  rowKey="name"
                  pagination={{ pageSize: 10, hideOnSinglePage: true }}
                  dataSource={data.goals.filter((g) => g.episode === selected)}
                  columns={[
                    { title: '目标', dataIndex: 'title' },
                    { title: '预期表现', dataIndex: 'target' },
                    { title: '目标日期', dataIndex: 'due_on' },
                  ]}
                  locale={{ emptyText: '本疗程暂无康复目标' }}
                />
              </ClinicalSection>
              <ClinicalSection
                title="关联医嘱与执行计划"
                icon={<LinkOutlined />}
                extra={
                  !mode &&
                  episode.status === 'Active' &&
                  data.editable &&
                  (data.can_create_plan || availableOrders.length > 0) && (
                    <Button type="primary" onClick={() => open('attach_order')}>
                      关联医嘱并制定治疗计划
                    </Button>
                  )
                }
              >
                <Table<Order>
                  scroll={{ x: 540 }}
                  rowKey="name"
                  size="small"
                  pagination={false}
                  dataSource={data.orders.filter((o) => o.episode === selected)}
                  columns={[
                    { title: '医嘱', dataIndex: 'name' },
                    { title: '治疗项目', dataIndex: 'therapy' },
                    { title: '次数', dataIndex: 'sessions' },
                    {
                      title: '治疗计划',
                      render: (_, o) => o.plans.join('、') || '未见可读计划',
                    },
                  ]}
                  locale={{ emptyText: '本疗程暂无已确认的关联医嘱' }}
                />
              </ClinicalSection>
              {episode.status === 'Active' &&
                data.editable &&
                !data.can_create_plan && (
                  <Alert
                    showIcon
                    type="info"
                    title={
                      data.can_read_plan
                        ? '可关联已有的治疗计划。生成新计划需要 Therapy Plan 新建权限，若站点启用提交还需提交权限。'
                        : '查看或关联执行计划需要 Therapy Plan 读取权限。'
                    }
                  />
                )}
            </>
          )}
          {mode && (
            <ClinicalSection
              title={
                {
                  create: '建立疗程',
                  save_goal: '填写康复目标',
                  attach_order: '关联医嘱与执行计划',
                }[mode]
              }
              icon={<FormOutlined />}
            >
              <div className={styles.formContext} ref={editTitle} tabIndex={-1}>
                <strong>患者 {patient}</strong>
                <span>本次就诊 {encounterKey}</span>
                {mode !== 'create' && <span>{episode?.title || selected}</span>}
              </div>
              <Form
                scrollToFirstError={{ focus: true, block: 'center' }}
                className={styles.formGrid}
                key={mode}
                layout="vertical"
                form={form}
                disabled={busy}
                onValuesChange={() => setDirty(true)}
                onFinish={save}
                preserve={false}
              >
                {mode === 'create' && (
                  <>
                    <Form.Item name="title" label="疗程名称" rules={required}>
                      <Input maxLength={140} />
                    </Form.Item>
                    <Form.Item name="team" label="责任治疗组" rules={required}>
                      <Select
                        showSearch={{ optionFilterProp: 'label' }}
                        options={data.teams}
                      />
                    </Form.Item>
                    <Form.Item
                      label="计划开始日期"
                      name="starts_on"
                      rules={required}
                    >
                      <Input type="date" />
                    </Form.Item>
                    <Form.Item
                      label="计划结束日期"
                      name="ends_on"
                      rules={required}
                    >
                      <Input type="date" />
                    </Form.Item>
                    <Form.Item
                      label="康复指征"
                      name="indication"
                      rules={required}
                    >
                      <Input.TextArea maxLength={2000} />
                    </Form.Item>
                  </>
                )}
                {mode === 'attach_order' && (
                  <>
                    {!availableOrders.length && (
                      <Alert
                        type="info"
                        showIcon
                        title="本次就诊暂无待关联的已确认康复医嘱。"
                      />
                    )}
                    <Form.Item
                      name="order"
                      label="已确认的医嘱"
                      rules={required}
                    >
                      <Select
                        showSearch={{ optionFilterProp: 'label' }}
                        placeholder="按医嘱号或项目查找"
                        options={availableOrders.map((o) => ({
                          value: o.name,
                          label: `${o.therapy} · ${o.sessions} 次 · ${o.starts_on} 至 ${o.ends_on} · ${o.name}`,
                        }))}
                      />
                    </Form.Item>
                  </>
                )}
                {mode === 'save_goal' && (
                  <>
                    {reports?.length === 0 && (
                      <Alert
                        type="info"
                        showIcon
                        title="本次就诊暂无可用的已完成评估报告。请先完成基线评估，再制定目标。"
                      />
                    )}
                    <Form.Item
                      name="baseline"
                      label="基线评估报告"
                      rules={required}
                    >
                      <Select
                        showSearch={{ optionFilterProp: 'label' }}
                        placeholder="选择基线评估报告"
                        loading={!reports}
                        options={reports || []}
                      />
                    </Form.Item>
                    <Form.Item name="title" label="目标名称" rules={required}>
                      <Input maxLength={160} />
                    </Form.Item>
                    <Form.Item
                      name="goal_type"
                      label="目标类型"
                      rules={required}
                    >
                      <Select
                        options={[
                          { value: 'Short Term', label: '短期' },
                          { value: 'Long Term', label: '长期' },
                        ]}
                      />
                    </Form.Item>
                    <Form.Item
                      name="description"
                      label="目标描述"
                      rules={required}
                    >
                      <Input.TextArea maxLength={4000} />
                    </Form.Item>
                    <Form.Item
                      name="baseline_observation"
                      label="基线表现"
                      rules={required}
                    >
                      <Input.TextArea maxLength={4000} />
                    </Form.Item>
                    <Form.Item
                      name="target"
                      label="预期达到的表现"
                      rules={required}
                    >
                      <Input.TextArea maxLength={4000} />
                    </Form.Item>
                    <Form.Item name="method" label="评价方式" rules={required}>
                      <Input maxLength={4000} />
                    </Form.Item>
                    <Form.Item name="due_on" label="目标日期" rules={required}>
                      <Input
                        type="date"
                        min={episode?.starts_on}
                        max={episode?.ends_on}
                      />
                    </Form.Item>
                  </>
                )}
                <Space wrap className={styles.formActions}>
                  <Button disabled={busy} onClick={() => open(undefined)}>
                    取消编辑
                  </Button>
                  <Button
                    type="primary"
                    htmlType="submit"
                    loading={busy}
                    disabled={
                      (mode === 'save_goal' && !reports?.length) ||
                      (mode === 'attach_order' && !availableOrders.length)
                    }
                  >
                    {mode === 'attach_order'
                      ? '确认关联医嘱与计划'
                      : mode === 'create'
                        ? '保存疗程'
                        : '保存目标'}
                  </Button>
                </Space>
              </Form>
            </ClinicalSection>
          )}
        </>
      )}
    </div>
  );
}

export default function PatientCourse(props: Props) {
  return (
    <CourseView key={`${props.patient}:${props.encounterKey}`} {...props} />
  );
}
