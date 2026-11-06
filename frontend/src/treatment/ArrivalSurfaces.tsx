import { Alert, App, Card, Checkbox, Descriptions, Input, Select, Space, Typography } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Button } from '../clinical/shared';
import { Loading, useRemote } from '../patient/shared';
import { ApiError, api } from '../services/api';
import type { Row } from '../services/types';
import { StateTag } from './workbenchA';
import './schedule.css';

const call = <R = Row>(method: string, args: Row = {}) =>
  api<R>(`treatment_v9_checkin.${method}`, args, true);
function KioskScreen() {
  const [value, setValue] = useState('');
  const [match, setMatch] = useState<Row>();
  const [receipt, setReceipt] = useState<Row>();
  const [help, setHelp] = useState<Row>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [online, setOnline] = useState(navigator.onLine);
  const [confirmed, setConfirmed] = useState(false);
  const [unknown, setUnknown] = useState(false);
  const request = useRef('');
  const helpRequest = useRef('');
  const lastActivity = useRef(Date.now());
  const generation = useRef(0);
  const status = useRemote(() => call('kiosk_status'), []);
  const reset = useCallback(() => {
    generation.current++;
    setValue('');
    setMatch(undefined);
    setReceipt(undefined);
    setHelp(undefined);
    setError('');
    setConfirmed(false);
    setUnknown(false);
    request.current = '';
    helpRequest.current = '';
    lastActivity.current = Date.now();
  }, []);
  useEffect(() => {
    const activity = () => {
      lastActivity.current = Date.now();
    };
    const network = () => {
      setOnline(navigator.onLine);
      if (!navigator.onLine) reset();
    };
    window.addEventListener('pointerdown', activity);
    window.addEventListener('keydown', activity);
    window.addEventListener('online', network);
    window.addEventListener('offline', network);
    const timer = window.setInterval(() => {
      if (Date.now() - lastActivity.current > 45000) reset();
    }, 1000);
    return () => {
      window.clearInterval(timer);
      generation.current++;
      window.removeEventListener('pointerdown', activity);
      window.removeEventListener('keydown', activity);
      window.removeEventListener('online', network);
      window.removeEventListener('offline', network);
    };
  }, [reset]);
  const run = async (fn: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
      if (e instanceof ApiError && e.status === 0) setUnknown(true);
    } finally {
      setBusy(false);
    }
  };
  const scan = () =>
    run(async () => {
      const seq = generation.current;
      const result = await call('kiosk_preview', { value });
      if (seq !== generation.current) return;
      setMatch(result);
      setReceipt(result.reused ? result : undefined);
      setConfirmed(false);
      setUnknown(false);
    });
  const confirm = () =>
    run(async () => {
      request.current = request.current || crypto.randomUUID();
      const seq = generation.current;
      const result = await call('kiosk_confirm', {
        value,
        preview_digest: match?.preview_digest,
        request_id: request.current,
        confirmed,
      });
      if (seq !== generation.current) return;
      setReceipt(result);
      setUnknown(false);
    });
  const askHelp = () =>
    run(async () => {
      helpRequest.current = helpRequest.current || crypto.randomUUID();
      const seq = generation.current;
      const result = await call('kiosk_help', { request_id: helpRequest.current });
      if (seq === generation.current) setHelp(result);
    });
  return (
    <main className="v9-kiosk" data-testid="treatment-kiosk">
      <header>
        <Space>
          <Typography.Text strong>{status.data?.title || '康复治疗自助签到'}</Typography.Text>
          <span>{status.data?.location}</span>
        </Space>
        <Typography.Text style={{ float: 'right' }}>{online ? '在线' : '离线'}</Typography.Text>
      </header>
      <Typography.Title level={2}>
        {help
          ? '人工协助指引'
          : receipt
            ? receipt.reused
              ? '您已签到，无需重复操作'
              : '签到成功，请到指定区域候诊'
            : match
              ? match.identity === 'Caregiver'
                ? '请核对代办身份与授权预约'
                : '请核对本人预约'
              : '请扫描就诊码签到'}
      </Typography.Title>
      <Loading busy={status.busy} error={status.error}>
        <Card className="v9-kiosk-card">
          {!online ? (
            <Alert showIcon type="warning" message="终端离线，请前往导诊台。当前未取得签到成功回执。" />
          ) : help ? (
            <>
              <Descriptions
                column={1}
                items={[{ key: 'service', label: '服务号', children: help.service_number }]}
              />
              <p>{help.message}</p>
              <p>求助不改变已有签到及预约状态。</p>
              <Button onClick={reset}>返回扫码欢迎页</Button>
            </>
          ) : receipt ? (
            <>
              <Descriptions
                column={1}
                items={[
                  { key: 'number', label: '排队号', children: receipt.arrival?.queue_number },
                  {
                    key: 'name',
                    label: receipt.identity === 'Caregiver' ? '授权患者' : '本人',
                    children: receipt.patient_name,
                  },
                  ...(receipt.identity === 'Caregiver'
                    ? [{ key: 'caregiver', label: '实际代办人', children: receipt.caregiver_name }]
                    : []),
                  { key: 'place', label: '候诊地点', children: receipt.location },
                  { key: 'arrival', label: '实际签到时间', children: receipt.arrival?.actual_at },
                ]}
              />
              <Alert showIcon message="请留意叫号。签到不代表已完成治疗。" />
              <div className="v9-footer">
                <Button onClick={askHelp}>请求人工帮助</Button>
                <Button type="primary" onClick={reset}>
                  完成并退出
                </Button>
              </div>
            </>
          ) : match ? (
            <>
              <Descriptions
                column={1}
                items={[
                  {
                    key: 'person',
                    label: match.identity === 'Caregiver' ? '授权患者' : '本人',
                    children: match.patient_name,
                  },
                  ...(match.identity === 'Caregiver'
                    ? [{ key: 'caregiver', label: '实际代办人', children: match.caregiver_name }]
                    : []),
                  { key: 'time', label: '本次预约', children: `${match.starts_at} — ${match.ends_at}` },
                  { key: 'location', label: '地点', children: match.location },
                  { key: 'state', label: '状态', children: <StateTag value={match.arrival?.status} /> },
                ]}
              />
              <Checkbox checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)}>
                {match.identity === 'Caregiver'
                  ? '信息正确，以上是我获授权代办的患者及本次预约'
                  : '信息正确，是本人本次预约'}
              </Checkbox>
              <div className="v9-footer">
                <Button onClick={reset}>不是本人，返回</Button>
                <Button onClick={askHelp}>请求人工帮助</Button>
                <Button
                  type="primary"
                  disabled={!confirmed || busy || unknown || !match.ready}
                  onClick={confirm}
                >
                  信息正确，确认到达
                </Button>
              </div>
            </>
          ) : (
            <>
              <Typography.Paragraph>请将本人就诊码对准扫码器。无法扫码请联系导诊台。</Typography.Paragraph>
              <Input.Password
                className="v9-kiosk-input"
                autoComplete="off"
                visibilityToggle={false}
                aria-label="扫描就诊码"
                value={value}
                onChange={(e) => setValue(e.target.value)}
                onPressEnter={() => void scan()}
                disabled={busy || !status.data}
              />
              <div className="v9-footer">
                <Button onClick={askHelp} disabled={busy || !status.data}>
                  无法扫码 / 人工协助
                </Button>
                <Button type="primary" disabled={!value || busy || !status.data} onClick={scan}>
                  扫描就诊码
                </Button>
              </div>
            </>
          )}
          {error && (
            <Alert
              showIcon
              type="warning"
              message={error}
              description="请勿重复提交；可核对原回执或请导诊人员协助。"
            />
          )}
          {unknown && (
            <Button disabled={!online || busy} onClick={scan}>
              联网核对原签到结果
            </Button>
          )}
        </Card>
      </Loading>
      <Typography.Paragraph type="secondary" style={{ textAlign: 'center' }}>
        请保护个人信息。45 秒无操作后自动清除此页面信息；原签到与排队号保留。
      </Typography.Paragraph>
    </main>
  );
}
export function Kiosk() {
  return (
    <App>
      <KioskScreen />
    </App>
  );
}

function WaitingScreen() {
  const options = useRemote(() => api<Row>('display_api.get_options'), []);
  const [company, setCompany] = useState('');
  const [scope, setScope] = useState('');
  const [area, setArea] = useState('');
  const [data, setData] = useState<Row>();
  const [error, setError] = useState('');
  useEffect(() => {
    if (options.data?.default_company) setCompany(options.data.default_company);
    if (options.data?.scopes?.length === 1) setScope(options.data.scopes[0].name);
  }, [options.data]);
  useEffect(() => {
    let live = true;
    let timer: number;
    const load = async () => {
      if (!company && !scope) {
        setData(undefined);
        return;
      }
      try {
        const result = await call('display', {
          company: company || null,
          scope: scope || null,
          area: area || null,
        });
        if (live) {
          setData(result);
          setError('');
        }
      } catch (e) {
        if (live) {
          setData(undefined);
          setError((e as Error).message);
        }
      } finally {
        if (live) timer = window.setTimeout(load, 5000);
      }
    };
    void load();
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [company, scope, area]);
  const areas = options.data?.display_only
    ? options.data.scopes?.find((r: Row) => r.name === scope)?.areas
    : options.data?.areas?.filter((r: Row) => r.company === company);
  return (
    <main className="v9-display" data-testid="treatment-waiting-display">
      <div className="v9-toolbar">
        {options.data?.display_only ? (
          <Select
            aria-label="展示授权范围"
            placeholder="选择展示授权范围"
            value={scope || undefined}
            onChange={setScope}
            options={options.data?.scopes?.map((r: Row) => ({ value: r.name, label: r.label }))}
          />
        ) : (
          <Select
            aria-label="展示机构"
            placeholder="选择机构"
            value={company || undefined}
            onChange={setCompany}
            options={options.data?.companies?.map((r: Row) => ({ value: r.name, label: r.name }))}
          />
        )}
        <Select
          placeholder="全部授权区域"
          allowClear
          value={area || undefined}
          onChange={(v) => setArea(v || '')}
          options={areas?.map((r: Row) => ({ value: r.name, label: r.label || r.display_label }))}
        />
      </div>
      <Typography.Title style={{ color: 'white' }}>
        {error ? '候诊叫号暂停' : '康复治疗候诊'}
      </Typography.Title>
      {options.error || error ? (
        <p>叫号服务暂不可用，已隐藏旧叫号内容。请听从现场工作人员指引。</p>
      ) : !data ? (
        <p>请选择当前授权展示范围。</p>
      ) : (
        <>
          <table>
            <thead>
              <tr>
                <th>排队号</th>
                <th>姓名</th>
                <th>前往地点</th>
              </tr>
            </thead>
            <tbody>
              {data.rows?.map((r: Row) => (
                <tr key={r.queue_number}>
                  <td>{r.queue_number}</td>
                  <td>{r.name}</td>
                  <td>{r.status === 'Called' ? r.location : '请继续候诊'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>{data.message}</p>
          <p>{data.server_now}</p>
        </>
      )}
      <p>请保持候诊区安静，留意叫号与现场指引。</p>
    </main>
  );
}
export function WaitingDisplay() {
  return (
    <App>
      <WaitingScreen />
    </App>
  );
}

export { PatientVisit } from './PatientArrival';
