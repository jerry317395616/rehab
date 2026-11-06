import { useLocation } from '@umijs/max';
import {
  Alert,
  Card,
  Checkbox,
  Descriptions,
  Form,
  Input,
  Select,
  Space,
  Tabs,
  Timeline,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useState } from 'react';
import { Button, ClinicalDate, PaginationBar, required } from '../clinical/shared';
import { ClinicalDrawer, CompactTable, Loading, useClinical, useRemote } from '../patient/shared';
import type { Row } from '../services/types';
import { type Context, Feedback, IdentityStrip, rowsOf, StateTag, T } from './workbenchA';
import './schedule.css';

export function Checkin(ctx: Context) {
  const c = useClinical();
  const location = useLocation();
  const q = new URLSearchParams(location.search);
  const selected = q.get('record') || q.get('task') || '';
  const [date, setDate] = useState(ctx.options?.date || dayjs().format('YYYY-MM-DD'));
  const [status, setStatus] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [pane, setPane] = useState('');
  const [receipt, setReceipt] = useState<Row>();
  const [form] = Form.useForm();
  const list = useRemote(
    () =>
      T('queue', {
        menu: '02',
        filters: {
          date,
          status,
          search,
          patient: ctx.patient,
          encounter: ctx.encounter === 'current' ? '' : ctx.encounter,
          episode: ctx.episode,
        },
        page,
      }),
    [date, status, search, page, ctx.patient, ctx.encounter, ctx.episode],
  );
  const detail = useRemote(
    () => (selected ? T('detail', { menu: '02', name: selected }) : Promise.resolve(undefined)),
    [selected],
  );
  const data = detail.data;
  const task = data?.task;
  const ledger = data?.arrival;
  const show = (r: Row) => {
    const v = new URLSearchParams(location.search);
    v.set('record', r.name);
    v.delete('task');
    c.go(`/04/02?${v}`);
  };
  const open = (mode: string) => {
    setPane(mode);
    setReceipt(undefined);
    form.resetFields();
    form.setFieldsValue({
      method: 'Manual',
      actual_at: ctx.options?.now || dayjs().format('YYYY-MM-DD HH:mm:ss'),
    });
  };
  const save = async () => {
    const v = await form.validateFields();
    const result = await c.perform(
      pane === 'manual' || pane === 'offline' ? 'checkin_arrive' : `checkin_${pane}`,
      pane === 'manual' || pane === 'offline'
        ? {
            task: task.name,
            expected_modified: task.modified,
            ...v,
            identity_confirmed: !!v.identity_confirmed,
          }
        : { name: task.name, expected_modified: ledger?.modified, reason: v.reason || '', ...v },
    );
    setReceipt(result);
    c.setDirty(false);
    list.reload();
    detail.reload();
  };
  return (
    <div className="v9-main" data-testid="treatment-checkin">
      <Tabs
        activeKey={status}
        onChange={(v) => {
          setStatus(v);
          setPage(1);
        }}
        items={[
          ['', '全部队列'],
          ['Not Arrived', '待签到'],
          ['Waiting', '候诊中'],
          ['Called', '已叫号'],
          ['Present', '已到场'],
          ['Missed', '过号'],
        ].map(([key, label]) => ({ key: key || '', label }))}
      />
      <div className="v9-toolbar">
        <Input.Search placeholder="患者 / 任务 / 排队号" allowClear onSearch={setSearch} />
        <ClinicalDate value={date} onChange={setDate} />
        <Button onClick={() => list.reload()}>刷新</Button>
      </div>
      <Card title="当日候诊队列">
        <Loading busy={list.busy} error={list.error}>
          <CompactTable
            rows={rowsOf(list.data)}
            rowSelection={{
              type: 'radio',
              selectedRowKeys: selected ? [selected] : [],
              onChange: (_: any, rows: Row[]) => rows[0] && show(rows[0]),
            }}
            columns={[
              { title: '排队号', dataIndex: 'queue_number' },
              { title: '患者', dataIndex: 'patient_name' },
              { title: '预约时间', render: (_: any, r: Row) => r.starts_at?.slice(11, 16) },
              {
                title: '项目 / 地点',
                render: (_: any, r: Row) => `${r.therapy_type || ''} · ${r.room_label || ''}`,
              },
              {
                title: '到达状态',
                render: (_: any, r: Row) => (
                  <StateTag
                    value={r.arrival_status || r.checkin_status || r.ledger?.status || 'Not Arrived'}
                  />
                ),
              },
              {
                title: '操作',
                render: (_: any, r: Row) => (
                  <Button type="link" onClick={() => show(r)}>
                    查看与办理
                  </Button>
                ),
              },
            ]}
          />
          <PaginationBar data={list.data} page={page} onChange={setPage} />
        </Loading>
        <Alert
          showIcon
          message="签到只登记到达。执行前仍须重新核对患者、医嘱和风险；叫号、到场均不自动开始治疗。"
        />
      </Card>
      {selected && (
        <Loading busy={detail.busy} error={detail.error}>
          {data && (
            <>
              <IdentityStrip data={data} />
              <div className="v9-two-columns">
                <Card title="预约与到达核对">
                  <Descriptions
                    column={1}
                    items={[
                      { key: 'task', label: '任务', children: task?.name },
                      {
                        key: 'appointment',
                        label: '预约',
                        children: task?.native_appointment || '康复治疗预约',
                      },
                      { key: 'period', label: '时段', children: `${task?.starts_at} — ${task?.ends_at}` },
                      { key: 'queue', label: '排队号', children: ledger?.queue_number || '尚未登记' },
                      {
                        key: 'status',
                        label: '到达状态',
                        children: <StateTag value={ledger?.status || 'Not Arrived'} />,
                      },
                      { key: 'at', label: '实际到达', children: ledger?.actual_at || ledger?.arrived_at },
                      {
                        key: 'by',
                        label: '登记人员',
                        children: ledger?.actor_name || ledger?.arrived_by_name || '—',
                      },
                    ]}
                  />
                </Card>
                <Card title="呼叫与到场记录">
                  <Timeline
                    items={(data.arrival?.record?.content?.events || data.events || []).map(
                      (r: Row, i: number) => ({
                        key: i,
                        children: (
                          <>
                            <strong>{r.action_label || r.action}</strong>
                            <p>
                              {r.at || r.event_time || r.creation} · {r.actor_name || '登记人员'}
                            </p>
                            <p>{r.reason || r.note}</p>
                          </>
                        ),
                      }),
                    )}
                  />
                </Card>
              </div>
              <div className="v9-footer">
                <Button onClick={() => open('manual')}>人工签到</Button>
                <Button onClick={() => open('offline')}>离线补登记核对</Button>
                <Button
                  disabled={!['Waiting', 'Called'].includes(ledger?.status)}
                  onClick={() => open('call')}
                >
                  叫号 / 再次呼叫
                </Button>
                <Button
                  disabled={!['Waiting', 'Called'].includes(ledger?.status)}
                  type="primary"
                  onClick={() => open('present')}
                >
                  患者到场确认
                </Button>
                <Button disabled={ledger?.status !== 'Called'} onClick={() => open('miss')}>
                  标记过号
                </Button>
                <Button disabled={ledger?.status !== 'Missed'} onClick={() => open('requeue')}>
                  过号重排
                </Button>
                <Button
                  disabled={!['Waiting', 'Called', 'Missed', 'Present'].includes(ledger?.status)}
                  danger
                  onClick={() => open('cancel')}
                >
                  取消到达
                </Button>
                <Button disabled={ledger?.status !== 'Cancelled'} onClick={() => open('restore')}>
                  恢复原到达
                </Button>
              </div>
            </>
          )}
        </Loading>
      )}
      <Card title="现场服务入口">
        <Space wrap>
          <Button onClick={() => window.open('/rehab/checkin-terminal', '_blank', 'noopener,noreferrer')}>
            自助签到终端
          </Button>
          <Button onClick={() => window.open('/rehab/waiting-display', '_blank', 'noopener,noreferrer')}>
            候诊大屏
          </Button>
          <Button onClick={() => window.open('/rehab/my-visit', '_blank', 'noopener,noreferrer')}>
            患者移动就诊计划
          </Button>
        </Space>
        <Typography.Paragraph type="secondary">
          终端、大屏和患者入口分别核验其授权，只显示对应范围的信息。
        </Typography.Paragraph>
      </Card>
      <ClinicalDrawer
        open={!!pane}
        onClose={() => setPane('')}
        title={
          {
            manual: '人工签到与身份核验登记',
            offline: '终端离线补登记核对',
            call: '叫号与重复呼叫',
            present: '患者到场确认',
            miss: '标记过号',
            requeue: '过号重排',
            cancel: '取消到达',
            restore: '恢复原到达',
          }[pane] || ''
        }
      >
        <IdentityStrip data={data} />
        <Form
          form={form}
          layout="vertical"
          onValuesChange={() => {
            c.setDirty(true);
            setReceipt(undefined);
          }}
        >
          {['manual', 'offline'].includes(pane) ? (
            <>
              <Alert
                showIcon
                message={
                  pane === 'offline'
                    ? '联网后按原任务逐项核对。服务器已有签到则沿用原号，不补造离线成功回执。'
                    : '核实患者本人及本次预约，保留实际到达、录入时间和操作人。'
                }
              />
              <Form.Item name="method" label="身份核对方式" rules={required}>
                <Select
                  options={[
                    { value: 'Manual', label: '患者号与本人姓名核对' },
                    { value: 'Offline Reconciled', label: '现场离线登记后核对' },
                  ]}
                />
              </Form.Item>
              <Form.Item name="patient_id" label="核对患者号" rules={required}>
                <Input autoComplete="off" />
              </Form.Item>
              <Form.Item name="patient_name" label="本人姓名" rules={required}>
                <Input autoComplete="off" />
              </Form.Item>
              <Form.Item name="actual_at" label="实际到达时间" rules={required}>
                <ClinicalDate time />
              </Form.Item>
              <Form.Item
                name="identity_confirmed"
                valuePropName="checked"
                rules={[
                  {
                    validator: (_, v) =>
                      v ? Promise.resolve() : Promise.reject(new Error('请完成身份核对')),
                  },
                ]}
              >
                <Checkbox>已当面核对患者本人及本次预约</Checkbox>
              </Form.Item>
            </>
          ) : (
            <Alert
              showIcon
              type={pane === 'cancel' ? 'warning' : 'info'}
              message={
                pane === 'cancel'
                  ? '仅撤销到达登记，保留原预约及原签到历史；不取消治疗预约，不登记未完成治疗。'
                  : pane === 'requeue'
                    ? '使用原任务和原排队号，保存队列位置变化及理由。'
                    : '保留呼叫及到场时间。此操作不写入治疗执行。'
              }
            />
          )}
          <Form.Item name="reason" label={pane === 'manual' ? '人工登记原因' : '处理说明'} rules={required}>
            <Input.TextArea rows={4} maxLength={2000} showCount />
          </Form.Item>
          <Feedback value={receipt} />
          <div className="v9-footer">
            <Button onClick={() => setPane('')}>返回</Button>
            <Button type="primary" disabled={c.writing || !!c.pending || !!receipt} onClick={save}>
              确认登记
            </Button>
          </div>
        </Form>
      </ClinicalDrawer>
    </div>
  );
}
