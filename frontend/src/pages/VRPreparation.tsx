import { CheckCircleFilled, ClockCircleOutlined, TeamOutlined } from '@ant-design/icons';
import { Alert, Button, Space, Spin, Tag } from 'antd';
import { useEffect, useRef, useState } from 'react';
import type { Row } from '../services/types';
import './vr-preparation.css';

export default function VRPreparation() {
  const token = useRef(window.location.hash.slice(1));
  const [context, setContext] = useState<Row>({});
  const [busy, setBusy] = useState(false);
  const [help, setHelp] = useState(false);
  const [review, setReview] = useState(false);
  const [error, setError] = useState('');

  async function request(action: string) {
    if (!token.current) { setContext({ status: 'Closed' }); return; }
    setBusy(true);
    setError('');
    try {
      const response = await fetch('/api/method/rehab.specialty_v14_vr.terminal', {
        method: 'POST', credentials: 'omit', headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify({ token: token.current, action }),
      });
      const data = await response.json();
      if (!response.ok || !data.message) throw new Error('连接未完成，请现场治疗师协助核对。');
      setContext(data.message);
      if (data.message.status === 'Closed' || data.message.status === 'Exited') token.current = '';
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    window.history.replaceState(window.history.state, '', window.location.pathname);
    void request('read');
  }, []);

  const closed = ['Exited', 'Closed'].includes(context.status);
  const understood = context.status === 'Understood';
  const waiting = understood && !review && !help;
  return <div className="vr-preparation">
    <header><strong><span>✚</span> 康复诊疗平台 · 康复服务</strong><span>患者训练指引</span></header>
    {error && <Alert showIcon type="error" message={error} />}
    {!context.status && busy ? <div className="vr-prep-loading"><Spin /></div> : closed
      ? <article className="vr-prep-exit"><CheckCircleFilled /><h1>{context.status === 'Exited' ? '已退出本次准备' : '本次准备已关闭'}</h1>
        <p>现场工作人员将协助您确认后续安排。</p><p>请等待治疗师指导。</p></article>
      : <>
        <div className="vr-prep-title"><div><span>{context.scene}</span>
          <h1>{waiting ? '患者准备确认与等待开始' : help ? '需要帮助与退出方式' : '患者指引与情景预览'}</h1></div>
          <Tag color="blue">{waiting ? '已理解 · 等待治疗师' : '准备中 · 尚未开始'}</Tag></div>
        <div className="vr-prep-grid">
          <section><div className="vr-prep-label">情景预览 <Tag>准备指引</Tag></div>
            {waiting ? <div className="vr-prep-wait"><ClockCircleOutlined /><h2>请等待治疗师</h2>
              <p>{context.understood_at}</p><p>治疗师会再次核对本次训练的准备情况。</p></div>
              : help ? <div className="vr-prep-wait"><h2>想休息或需要帮助时</h2><p>请立即告诉现场治疗师。</p><p>准备阶段可选择退出。训练中的停止方式由现场治疗师说明。</p></div>
                : <><h2>{context.prompt || context.scene}</h2>
                  {(context.preview_items || []).length > 0 && <div className="vr-prep-objects">
                    {(context.preview_items || []).map((item: Row) => <div key={item.label}>
                      <ScenarioIcon kind={item.icon} /><strong>{item.label}</strong>
                    </div>)}</div>}
                  <ol>{(context.steps || []).map((step: string, index: number) => <li key={index}>{step}</li>)}</ol></>}
          </section>
          <section><h2>开始前请确认</h2>
            <ol><li>听清提示，按步骤操作。</li><li>出现不适时，立即告知治疗师。</li><li>需要休息时，可以退出准备。</li></ol>
            <Button type="link" icon={<TeamOutlined />} onClick={() => setHelp(!help)}>{help ? '返回情景预览' : '需要帮助与退出方式'}</Button>
          </section>
        </div>
        <footer><span>请在治疗师指导下完成训练。</span><Space>
          {understood ? <Button onClick={() => { setHelp(false); setReview(!review); }}>{review ? '返回等待' : '重新查看指引'}</Button>
            : <Button type="primary" loading={busy} onClick={() => void request('understand')}>我已了解</Button>}
          <Button disabled={busy} onClick={() => void request('exit')}>{waiting ? '提出退出' : '退出本次准备'}</Button>
        </Space></footer>
      </>}
  </div>;
}

function ScenarioIcon({ kind }: { kind: string }) {
  return <svg viewBox="0 0 150 130" aria-hidden="true">
    {kind === 'Cup' ? <g fill="#cce6ff" stroke="#3b87ca" strokeWidth="4">
      <path d="M38 31h64v69q-3 16-32 16t-32-16z" /><ellipse cx="70" cy="31" rx="32" ry="10" fill="#f4faff" />
      <path d="M103 43q36 0 31 27t-30 18" fill="none" strokeWidth="7" /></g>
      : kind === 'Towel' ? <g><rect x="23" y="30" width="105" height="73" rx="10" fill="#e1eee6" stroke="#67a188" strokeWidth="4" />
        <path d="M28 42h95M28 90h95" stroke="#92b9a7" strokeWidth="5" />
        <path d="M48 32v70" stroke="#b8d4c5" strokeWidth="3" /></g>
        : <g transform="rotate(-25 75 65)" stroke="#d1a24b" strokeWidth="4">
          <circle cx="55" cy="48" r="24" fill="#ffe7ae" /><circle cx="55" cy="48" r="10" fill="#fff" />
          <path d="M55 72v43h15v-13h13V89H69V72" fill="#ffe7ae" /></g>}
  </svg>;
}
