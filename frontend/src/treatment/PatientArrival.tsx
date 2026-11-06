import {
  Alert,
  App,
  Card,
  Checkbox,
  Descriptions,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Typography,
} from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Button, ClinicalDate, required } from '../clinical/shared';
import { CompactTable, Loading, useRemote } from '../patient/shared';
import { ApiError, api } from '../services/api';
import type { Row } from '../services/types';
import { StateTag } from './workbenchA';
import './schedule.css';

const call = (method: string, data: Row = {}) => api<Row>(`treatment_v9_patient.${method}`, data, true);

function PatientVisitScreen() {
  const { message } = App.useApp();
  const portal = useRemote(() => call('get_portal'), []);
  const [selection, setSelection] = useState('');
  const delegated = selection.startsWith('delegate:');
  const access = delegated ? selection.slice(9) : selection;
  const [task, setTask] = useState('');
  const [station, setStation] = useState('');
  const [taskPage, setTaskPage] = useState(1);
  const [terminalPage, setTerminalPage] = useState(1);
  const [pass, setPass] = useState<Row>();
  const [confirmed, setConfirmed] = useState(false);
  const [expires, setExpires] = useState(0);
  const [busy, setBusy] = useState(false);
  const [unknown, setUnknown] = useState(false);
  const [codeNotice, setCodeNotice] = useState('');
  const request = useRef('');
  const generation = useRef(0);
  const [grantOpen, setGrantOpen] = useState(false);
  const [grantPreview, setGrantPreview] = useState<Row>();
  const [grantInput, setGrantInput] = useState<Row>();
  const [grantConfirmed, setGrantConfirmed] = useState(false);
  const [grantUnknown, setGrantUnknown] = useState(false);
  const grantRequest = useRef('');
  const [grantForm] = Form.useForm();
  const [revoke, setRevoke] = useState<Row>();
  const [revokeReason, setRevokeReason] = useState('');
  const details = useRemote(
    () =>
      access
        ? call('get_options', {
            name: access,
            delegated: delegated ? 1 : 0,
            page: taskPage,
            terminal_page: terminalPage,
          })
        : Promise.resolve(undefined),
    [access, delegated, taskPage, terminalPage],
  );
  const checkins = useRemote(
    () =>
      access && !delegated
        ? api<Row>('patient_visit_api.get_my_checkins', { name: access }, true)
        : Promise.resolve(undefined),
    [access, delegated],
  );
  const clearCode = useCallback(() => {
    generation.current++;
    setPass(undefined);
    setConfirmed(false);
    setUnknown(false);
    setCodeNotice('');
    request.current = '';
  }, []);
  // biome-ignore lint/correctness/useExhaustiveDependencies: selection owns every input and pending QR response.
  useEffect(() => {
    clearCode();
    setTask('');
    setStation('');
    setTaskPage(1);
    setTerminalPage(1);
    setGrantOpen(false);
  }, [selection, clearCode]);
  useEffect(
    () => () => {
      generation.current++;
    },
    [],
  );
  useEffect(() => {
    if (delegated && details.data) {
      setTask(details.data.tasks?.[0]?.name || '');
      setStation(details.data.stations?.[0]?.name || '');
    }
  }, [delegated, details.data]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: QR lifetime must not restart for unstable useRemote.reload callbacks.
  useEffect(() => {
    if (!pass) return;
    let live = true;
    const until = Date.now() + pass.valid_for_seconds * 1000;
    let poll: number;
    const tick = window.setInterval(() => {
      const remaining = Math.max(0, Math.floor((until - Date.now()) / 1000));
      setExpires(remaining);
      if (!remaining) {
        setPass(undefined);
        setCodeNotice('到诊码已过期，请重新生成。');
      }
    }, 1000);
    const verify = async () => {
      try {
        const state = await api<Row>(
          delegated ? 'treatment_v9_patient.pass_state' : 'arrival_pass_api.get_state',
          { name: pass.name },
          true,
        );
        if (!live) return;
        if (!state.active) {
          setPass(undefined);
          setCodeNotice('到诊码已使用或失效，请核对签到进度。');
          details.reload();
          checkins.reload();
        } else poll = window.setTimeout(verify, 5000);
      } catch (e) {
        if (live) {
          setPass(undefined);
          setCodeNotice((e as Error).message || '无法核对当前授权，到诊码已隐藏。');
        }
      }
    };
    poll = window.setTimeout(verify, 5000);
    const offline = () => {
      setPass(undefined);
      setCodeNotice('连接已断开，到诊码已隐藏；请联网重新核对。');
    };
    window.addEventListener('offline', offline);
    return () => {
      live = false;
      window.clearInterval(tick);
      window.clearTimeout(poll);
      window.removeEventListener('offline', offline);
    };
  }, [pass, delegated]);
  const issue = async () => {
    if (busy) return;
    setBusy(true);
    const seq = generation.current;
    request.current ||= crypto.randomUUID();
    try {
      const result = await api<Row>(
        delegated ? 'treatment_v9_patient.create_pass' : 'arrival_pass_api.create_pass',
        delegated
          ? { name: access, request_id: request.current, confirmed }
          : {
              name: access,
              treatment_task: task,
              station,
              policy_digest: details.data?.policy_digest,
              request_id: request.current,
              confirmed,
            },
        true,
      );
      if (seq !== generation.current) return;
      setPass(result);
      setExpires(result.valid_for_seconds);
      setUnknown(false);
      setCodeNotice('');
      request.current = '';
    } catch (e) {
      if (seq === generation.current) {
        setUnknown(e instanceof ApiError && e.status === 0);
        if (!(e instanceof ApiError && e.status === 0)) {
          request.current = '';
          setPass(undefined);
        }
      }
      throw e;
    } finally {
      setBusy(false);
    }
  };
  const grantPreviewAction = async () => {
    const values = await grantForm.validateFields();
    const input = { ...values, name: access, treatment_task: task, station };
    setBusy(true);
    try {
      const result = await call('preview_delegation', input);
      setGrantInput(input);
      setGrantPreview(result);
      setGrantConfirmed(false);
      grantRequest.current = '';
    } finally {
      setBusy(false);
    }
  };
  const authorize = async () => {
    grantRequest.current ||= crypto.randomUUID();
    setBusy(true);
    try {
      await call('create_delegation', {
        ...grantInput,
        preview_digest: grantPreview?.preview_digest,
        request_id: grantRequest.current,
        confirmed: grantConfirmed,
      });
      setGrantUnknown(false);
      setGrantOpen(false);
      portal.reload();
      message.success('已授权所选照护者代办本次行政签到。');
    } catch (e) {
      setGrantUnknown(e instanceof ApiError && e.status === 0);
      throw e;
    } finally {
      setBusy(false);
    }
  };
  const choices = [
    ...(portal.data?.accesses || [])
      .filter((r: Row) => r.status === 'Active' && r.consented_at)
      .map((r: Row) => ({ value: r.name, label: `本人 · ${r.patient_name} · ${r.company}` })),
    ...(portal.data?.delegations || []).map((r: Row) => ({
      value: `delegate:${r.name}`,
      label: `代办人 ${r.caregiver_name} · 授权患者 ${r.patient_name} · ${r.starts_at || ''} · ${r.therapy_type || ''} · ${r.company}`,
    })),
  ];
  return (
    <main className="v9-kiosk v9-mobile-execution" data-testid="treatment-my-visit">
      <Typography.Title level={2}>我的就诊码与今日计划</Typography.Title>
      <Loading busy={portal.busy} error={portal.error}>
        <Card title="当前就诊身份">
          <Select
            style={{ width: '100%' }}
            placeholder="选择已核验的本人或明确获授权的代办身份"
            value={selection || undefined}
            onChange={setSelection}
            disabled={busy || unknown || grantUnknown}
            options={choices}
          />
          {portal.data && !choices.length && (
            <Empty description="当前账号没有有效就诊或代办授权，请联系医院核对。" />
          )}
          <Button onClick={() => portal.reload()} disabled={busy}>
            核对当前授权
          </Button>
        </Card>
      </Loading>
      {access && (
        <>
          <Loading busy={details.busy} error={details.error}>
            <Card title={delegated ? '受托代办的本次到达' : '今日计划'}>
              {delegated && (
                <Alert
                  showIcon
                  message={`代办人：${details.data?.identity?.caregiver_name || '待核验'} · 授权患者：${details.data?.identity?.patient_name || '待核验'}`}
                  description="仅代办本次预约行政签到。临床同意、电子签章和治疗执行需由相应本人完成。"
                />
              )}
              <CompactTable
                rows={(details.data?.tasks || []).map((r: Row) => ({ ...r, title: '本次治疗预约' }))}
                columns={[
                  { title: '时间', dataIndex: 'starts_at' },
                  { title: '项目', dataIndex: 'therapy_type' },
                  { title: '地点', dataIndex: 'location' },
                  {
                    title: '行政签到',
                    render: (_: any, r: Row) => <StateTag value={r.arrival?.status || 'Not Arrived'} />,
                  },
                  { title: '排队号', render: (_: any, r: Row) => r.arrival?.queue_number || '—' },
                  {
                    title: '操作',
                    render: (_: any, r: Row) => (
                      <Button
                        disabled={busy || unknown || delegated}
                        onClick={() => {
                          clearCode();
                          setTask(r.name || r.treatment_task);
                        }}
                      >
                        选择本次预约
                      </Button>
                    ),
                  },
                ]}
              />
              {!!details.data?.unavailable_task_count && (
                <Alert
                  showIcon
                  type="warning"
                  message="部分安排的当前来源权限已变化，暂不可核对，请联系医院。"
                />
              )}
              {!delegated && (
                <div className="v9-footer">
                  <Button
                    disabled={busy || unknown || details.busy || taskPage <= 1}
                    onClick={() => {
                      clearCode();
                      setTask('');
                      setTaskPage((p) => p - 1);
                    }}
                  >
                    上一页安排
                  </Button>
                  <span>安排第 {taskPage} 页</span>
                  <Button
                    disabled={busy || unknown || details.busy || !details.data?.has_more}
                    onClick={() => {
                      clearCode();
                      setTask('');
                      setTaskPage((p) => p + 1);
                    }}
                  >
                    下一页安排
                  </Button>
                </div>
              )}
              <Select
                style={{ width: '100%', marginTop: 16 }}
                placeholder="选择本次预约"
                value={task || undefined}
                disabled={busy || unknown || delegated}
                onChange={(v) => {
                  clearCode();
                  setTask(v);
                }}
                options={details.data?.tasks?.map((r: Row) => ({
                  value: r.name || r.treatment_task,
                  label: `${r.starts_at} · ${r.therapy_type}`,
                }))}
              />
              <Select
                style={{ width: '100%', marginTop: 16 }}
                placeholder="选择就诊现场终端"
                value={station || undefined}
                disabled={busy || unknown || delegated}
                onChange={(v) => {
                  clearCode();
                  setStation(v);
                }}
                options={details.data?.stations?.map((r: Row) => ({
                  value: r.name,
                  label: `${r.title} · ${r.location}`,
                }))}
              />
              {!delegated && (
                <div className="v9-footer">
                  <Button
                    disabled={busy || unknown || details.busy || terminalPage <= 1}
                    onClick={() => {
                      clearCode();
                      setStation('');
                      setTerminalPage((p) => p - 1);
                    }}
                  >
                    上一页终端
                  </Button>
                  <span>终端第 {terminalPage} 页</span>
                  <Button
                    disabled={busy || unknown || details.busy || !details.data?.station_has_more}
                    onClick={() => {
                      clearCode();
                      setStation('');
                      setTerminalPage((p) => p + 1);
                    }}
                  >
                    下一页终端
                  </Button>
                </div>
              )}
              <p>
                {typeof details.data?.policy === 'string' ? details.data.policy : details.data?.policy?.text}
              </p>
              <Checkbox
                checked={confirmed}
                disabled={busy || unknown}
                onChange={(e) => setConfirmed(e.target.checked)}
              >
                {delegated
                  ? '我以本人照护者账号代办以上授权患者的本次行政到达'
                  : '本人确认，仅用于所选预约和现场终端签到'}
              </Checkbox>
              <div className="v9-footer">
                <Button
                  type="primary"
                  disabled={!task || !station || !confirmed || busy || unknown || !details.data}
                  onClick={issue}
                >
                  {pass ? '刷新就诊码' : '生成就诊码'}
                </Button>
                {unknown && (
                  <Button disabled={busy} onClick={issue}>
                    核对原生成请求
                  </Button>
                )}
                {!delegated && (
                  <Button
                    disabled={!task || !station || busy || unknown}
                    onClick={() => {
                      grantForm.resetFields();
                      setGrantPreview(undefined);
                      setGrantInput(undefined);
                      setGrantConfirmed(false);
                      setGrantUnknown(false);
                      setGrantOpen(true);
                    }}
                  >
                    授权照护者代办
                  </Button>
                )}
              </div>
              {pass && (
                <div style={{ textAlign: 'center' }}>
                  <img src={pass.qr_image} alt="本次受控就诊码" style={{ maxWidth: '100%', width: 240 }} />
                  <p>
                    剩余 {expires} 秒 · {pass.station?.location}
                  </p>
                </div>
              )}
              {codeNotice && <Alert showIcon type="warning" message={codeNotice} />}
              <Alert showIcon message="二维码不含完整医疗信息。仅向本次指定终端展示，失效后请重新获取。" />
            </Card>
          </Loading>
          <Loading busy={checkins.busy} error={checkins.error}>
            <Card title={delegated ? '本次代办签到进度' : '本人签到记录'}>
              <CompactTable
                rows={
                  delegated
                    ? details.data?.arrival
                      ? [details.data.arrival]
                      : []
                    : checkins.data?.checkins || []
                }
                columns={[
                  { title: '签到时间', render: (_: any, r: Row) => r.confirmed_at || r.actual_at || '—' },
                  { title: '排队号', dataIndex: 'queue_number' },
                  { title: '状态', render: (_: any, r: Row) => <StateTag value={r.status} /> },
                ]}
              />
              <Button
                onClick={() => {
                  details.reload();
                  checkins.reload();
                }}
              >
                核对签到进度
              </Button>
            </Card>
          </Loading>
        </>
      )}
      <Card title="本人发出的照护者授权">
        <CompactTable
          rows={portal.data?.issued_delegations || []}
          columns={[
            { title: '照护者', dataIndex: 'caregiver_name' },
            { title: '截止时间', dataIndex: 'expires_at' },
            {
              title: '状态',
              render: (_: any, r: Row) => (r.status === 'Active' ? '有效' : '已失效，可撤回'),
            },
            {
              title: '操作',
              render: (_: any, r: Row) => (
                <Button
                  onClick={() => {
                    setRevoke(r);
                    setRevokeReason('');
                  }}
                >
                  撤回授权
                </Button>
              ),
            },
          ]}
        />
      </Card>
      <Modal
        title="本人明确授权照护者"
        open={grantOpen}
        onCancel={() => {
          if (!busy && !grantUnknown) setGrantOpen(false);
        }}
        maskClosable={false}
        footer={null}
        destroyOnHidden
      >
        <Form
          form={grantForm}
          layout="vertical"
          disabled={busy || grantUnknown}
          onValuesChange={() => {
            setGrantPreview(undefined);
            setGrantInput(undefined);
            setGrantConfirmed(false);
          }}
        >
          <Form.Item name="caregiver" label="照护者患者服务账号" rules={required}>
            <Input placeholder="输入已启用的照护者门户账号，由下一步核对姓名" autoComplete="off" />
          </Form.Item>
          <Form.Item name="expires_at" label="授权截止时间（院内时间）" rules={required}>
            <ClinicalDate time />
          </Form.Item>
        </Form>
        <Button disabled={busy || grantUnknown} onClick={grantPreviewAction}>
          核对人员及授权范围
        </Button>
        {grantPreview && (
          <>
            <Descriptions
              column={1}
              items={[
                { key: 'patient', label: '授权患者', children: grantPreview.patient_name },
                { key: 'caregiver', label: '代办人', children: grantPreview.caregiver_name },
                {
                  key: 'task',
                  label: '当日预约',
                  children: `${grantPreview.task?.starts_at} · ${grantPreview.task?.therapy_type}`,
                },
                { key: 'station', label: '唯一现场终端', children: grantPreview.station },
                { key: 'expiry', label: '截止', children: grantPreview.expires_at },
              ]}
            />
            <Alert showIcon message={grantPreview.policy} />
            <Checkbox
              checked={grantConfirmed}
              disabled={busy || grantUnknown}
              onChange={(e) => setGrantConfirmed(e.target.checked)}
            >
              本人已核对上述人员、预约和范围，自愿授权，知悉可随时撤回
            </Checkbox>
            <div className="v9-footer">
              <Button type="primary" disabled={!grantConfirmed || busy || grantUnknown} onClick={authorize}>
                确认授权本次代办
              </Button>
              {grantUnknown && (
                <Button disabled={busy} onClick={authorize}>
                  核对原授权请求
                </Button>
              )}
            </div>
          </>
        )}
        {grantUnknown && (
          <Alert type="warning" showIcon message="原授权结果待核对，输入已保留；请核对原请求后继续。" />
        )}
      </Modal>
      <Modal
        title="撤回本人代办授权"
        open={Boolean(revoke)}
        onCancel={() => setRevoke(undefined)}
        footer={null}
      >
        <p>撤回后，此授权下的到诊码立即失效。原签到及审计记录持续保留。</p>
        <Input.TextArea
          aria-label="撤回原因"
          value={revokeReason}
          onChange={(e) => setRevokeReason(e.target.value)}
        />
        <div className="v9-footer">
          <Button
            type="primary"
            disabled={!revokeReason.trim()}
            onClick={async () => {
              await call('revoke_delegation', {
                name: revoke?.name,
                expected_modified: revoke?.modified,
                reason: revokeReason,
              });
              setRevoke(undefined);
              clearCode();
              portal.reload();
              message.success('已撤回代办授权。');
            }}
          >
            确认撤回
          </Button>
        </div>
      </Modal>
    </main>
  );
}
export function PatientVisit() {
  return (
    <App>
      <PatientVisitScreen />
    </App>
  );
}
