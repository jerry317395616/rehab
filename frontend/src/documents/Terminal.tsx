import { Alert, App, Button, Card, Checkbox, Descriptions, Result, Space, Spin, Typography } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Row } from '../services/types';
import { DocumentColumns, DocumentPaper, SignatureCanvas } from './DocumentParts';

async function terminalCall(method: string, data: Row) {
  const response = await fetch(`/api/method/rehab.document_v10_terminal.${method}`, {
    method: 'POST',
    credentials: 'same-origin',
    redirect: 'error',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      'X-Frappe-CSRF-Token':
        document.querySelector<HTMLMetaElement>('meta[name="frappe-csrf-token"]')?.content || '',
    },
    body: JSON.stringify(data),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok || result.exc) {
    let message = '本次签署会话无效、已到期或正文已变更，请工作人员重新核验。';
    try {
      const messages = JSON.parse(result._server_messages || '[]');
      if (messages[0]) message = JSON.parse(messages[0]).message.replace(/<[^>]+>/g, '');
    } catch {
      /* use the safe generic message */
    }
    const error = new Error(message) as Error & { status: number };
    error.status = response.status;
    throw error;
  }
  return result.message as Row;
}
function TerminalView() {
  const token = useRef(new URLSearchParams(window.location.hash.slice(1)).get('token') || '');
  const [session, setSession] = useState<Row>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [signature, setSignature] = useState('');
  const [strokes, setStrokes] = useState<Row[]>([]);
  const [receipt, setReceipt] = useState<Row>();
  const [ended, setEnded] = useState(false);
  const [closed, setClosed] = useState(false);
  const [unknown, setUnknown] = useState(false);
  const [now, setNow] = useState(Date.now());
  const [deadline, setDeadline] = useState(0);
  const request = useRef(crypto.randomUUID());
  const active = useRef(false);
  const load = useCallback(async () => {
    if (!token.current || active.current) return;
    active.current = true;
    setBusy(true);
    setError('');
    try {
      const response = await terminalCall('get_session', { token: token.current });
      setSession(response);
      setDeadline(typeof response.expires_in === 'number' ? Date.now() + response.expires_in * 1000 : 0);
      if (response.capture || response.status === 'Captured') setReceipt(response.capture || response);
      setUnknown(false);
    } catch (e) {
      setSession(undefined);
      setReceipt(undefined);
      setSignature('');
      setStrokes([]);
      setConfirmed(false);
      if ((e as Error & { status?: number }).status === 403) token.current = '';
      setError((e as Error).message);
    } finally {
      active.current = false;
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    window.history.replaceState(null, '', window.location.pathname);
    if (ended) return;
    if (!token.current) {
      setError('本次签署窗口未获授权，请联系工作人员重新核验并开启。');
      return;
    }
    void load();
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    const restored = (event: PageTransitionEvent) => {
      if (event.persisted) {
        setSession(undefined);
        setReceipt(undefined);
        setSignature('');
        setStrokes([]);
        setConfirmed(false);
      }
      if (!ended) void load();
    };
    window.addEventListener('pageshow', restored);
    return () => {
      clearInterval(timer);
      window.removeEventListener('pageshow', restored);
    };
  }, [load, ended]);
  const expired = !!deadline && now >= deadline;
  useEffect(() => {
    if (!expired) return;
    token.current = '';
    setSession(undefined);
    setReceipt(undefined);
    setSignature('');
    setStrokes([]);
    setConfirmed(false);
    setError('本次签署会话已到期，内容已清除。请工作人员重新核验并开启。');
  }, [expired]);
  const capture = async () => {
    if (active.current || !confirmed || !strokes.length || expired || ended || unknown) return;
    active.current = true;
    setBusy(true);
    setError('');
    try {
      const result = await terminalCall('capture', {
        token: token.current,
        request: request.current,
        strokes,
        confirmed: true,
      });
      setReceipt(result);
      setSignature('');
      setStrokes([]);
      setConfirmed(false);
    } catch (e) {
      if ((e as Error & { status?: number }).status === 403) {
        token.current = '';
        setSession(undefined);
        setSignature('');
        setStrokes([]);
        setConfirmed(false);
      } else setUnknown(true);
      setError(`${(e as Error).message} 如提交结果不明确，请先查询本次回执。`);
    } finally {
      active.current = false;
      setBusy(false);
    }
  };
  const end = async () => {
    if (active.current) return;
    setEnded(true);
    setSession(undefined);
    setReceipt(undefined);
    setSignature('');
    setStrokes([]);
    setConfirmed(false);
    setError('');
    active.current = true;
    setBusy(true);
    try {
      await terminalCall('close', { token: token.current });
      token.current = '';
      setClosed(true);
    } catch {
      setError('本端内容已清除，服务器结束回执尚未确认，请重试结束本次窗口。');
    } finally {
      active.current = false;
      setBusy(false);
    }
  };
  if (ended)
    return (
      <main className="document-terminal">
        <Result
          status={closed ? 'success' : 'info'}
          title="本次签署窗口已结束"
          subTitle={
            closed
              ? '当前患者与文书内容已清除。下一位患者须由工作人员重新核验。'
              : error || '正在确认会话结束…'
          }
          extra={
            !closed && (
              <Button loading={busy} onClick={end}>
                重试结束窗口
              </Button>
            )
          }
        />
      </main>
    );
  const proxy = session?.mode === 'proxy';
  return (
    <main className="document-terminal" data-testid="document-patient-terminal">
      <div className="document-terminal-header">
        <strong>康复医学科 · 本次文书确认</strong>
        <span>患者专用窗口 · 独立患者设备</span>
      </div>
      <Spin spinning={busy}>
        <Typography.Title level={3}>
          {receipt
            ? proxy
              ? '代理签署已保存'
              : '本人确认已保存'
            : proxy
              ? '本次知情同意代理签署'
              : '本次文书本人确认'}
        </Typography.Title>
        {error && <Alert showIcon type="error" title={error} />}
        {expired && !receipt && (
          <Alert showIcon type="warning" title="本次签署会话已到期，请工作人员重新核验后开启" />
        )}
        {session && (
          <>
            <div className="document-muted">
              {session.patient_display} · {session.name} · V{session.revision}
            </div>
            <DocumentColumns
              primary={
                receipt ? (
                  <Card title={proxy ? '代理签署回执' : '本人确认回执'}>
                    <Descriptions
                      column={1}
                      items={[
                        { key: 'doc', label: '本次文书', children: `${session.name} V${session.revision}` },
                        {
                          key: 'signer',
                          label: '实际签署人',
                          children: receipt.signer_display || session.signer_display,
                        },
                        { key: 'time', label: '保存时间', children: receipt.captured_at },
                        { key: 'receipt', label: '回执编号', children: receipt.receipt || receipt.name },
                      ]}
                    />
                    <Alert type="success" showIcon title="本次手写确认已保存，属于非CA确认记录" />
                  </Card>
                ) : (
                  <DocumentPaper
                    record={{ ...session, patient_name: session.patient_display, status: session.status }}
                  />
                )
              }
              secondary={
                <Space orientation="vertical" style={{ width: '100%' }}>
                  <Card title={`当前签署人：${session.signer_display}`}>
                    <p>
                      {proxy
                        ? '请由已核验代理人本人确认正文并手写签名。'
                        : '请由当前患者本人确认正文并手写签名。'}
                    </p>
                    <Typography.Text type="secondary">证据类型：手写图像确认，非CA证书签名</Typography.Text>
                    {!receipt && (
                      <>
                        <Checkbox
                          checked={confirmed}
                          disabled={expired || unknown || busy}
                          onChange={(e) => setConfirmed(e.target.checked)}
                        >
                          {proxy
                            ? '我已阅读本次文书，确认以已核验的真实代理身份签署'
                            : '我已阅读本次文书，确认由我本人签署'}
                        </Checkbox>
                        <SignatureCanvas
                          value={signature}
                          onChange={setSignature}
                          onStrokes={setStrokes}
                          disabled={expired || unknown || busy}
                        />
                      </>
                    )}
                  </Card>
                  <Card title="本次核验范围">
                    <Descriptions
                      column={1}
                      items={[
                        { key: 'patient', label: '患者', children: session.patient_display },
                        {
                          key: 'document',
                          label: '文书版本',
                          children: `${session.name} V${session.revision}`,
                        },
                        { key: 'signer', label: '实际签署人', children: session.signer_display },
                        { key: 'expiry', label: '会话有效期', children: session.expires_at },
                      ]}
                    />
                  </Card>
                </Space>
              }
            />
          </>
        )}
        <div className="document-actions">
          <Typography.Text type="secondary">
            信息有误时请联系工作人员，不在本窗口切换患者或签署人。
          </Typography.Text>
          <Space>
            {unknown && (
              <Button disabled={busy} onClick={load}>
                查询本次保存回执
              </Button>
            )}
            {session && !receipt && (
              <Button
                type="primary"
                disabled={!confirmed || !signature || !strokes.length || expired || unknown || busy}
                onClick={capture}
              >
                保存{proxy ? '代理签署' : '本人确认'}
              </Button>
            )}
            <Button disabled={busy} onClick={end}>
              {receipt ? '结束本次签署' : '取消并结束'}
            </Button>
          </Space>
        </div>
      </Spin>
    </main>
  );
}
export default function DocumentTerminal() {
  return (
    <App>
      <TerminalView />
    </App>
  );
}
