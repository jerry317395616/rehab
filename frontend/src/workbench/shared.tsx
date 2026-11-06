import { ProCard, ProTable } from '@ant-design/pro-components';
import { history, useLocation } from '@umijs/max';
import { Alert, App, Button, Descriptions, Empty, Result, Skeleton, Space, Tag, Typography } from 'antd';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useClinical } from '../patient/shared';
import { api, ApiError } from '../services/api';
import type { Row } from '../services/types';

export const V = <T = Row>(method: string, args: Row = {}, write = false) =>
  api<T>('workbench_v15_api.' + method, args, write);
export const labels: Record<string, string> = {
  Assigned: '待评估', 'In Progress': '进行中', Scheduled: '待执行', Accepted: '已接收', Completed: '已完成',
  'Not Completed': '未完成', Cancelled: '已取消', Pending: '待接收', Withdrawn: '已撤回',
  Read: '已读', Unread: '未读', Delivered: '已送达', Failed: '明确失败', Unknown: '结果待核实',
  Queued: '待发', Sending: '发送中', Suppressed: '已阻断', 'Waiting Configuration': '等待渠道配置',
  'Provider Accepted': '待送达回执', Rejected: '已拒绝', Skipped: '已跳过', Ready: '已生成',
  Inpatient: '住院', Outpatient: '门诊', Verified: '已核验', Mismatch: '核验不符', Superseded:'原版本已失效',
};
export const LIVE = ['Assigned','In Progress','Scheduled','Accepted','Verified','Mismatch'];
export const shortDate = (v?: string) => v?.slice(0,16) || '—';
export const clock = (v?: string) => v && v.length > 10 ? v.slice(11,16) : '—';
export const patient = (r: Row) => [r.patient_name, r.patient].filter(Boolean).join(' · ') || '—';
export const visit = (r: Row) => [r.encounter?.replace(/^(ip|pe):/,''),r.episode].filter(Boolean).join(' / ') || '待核对';
export const val = (n: any) => n === undefined || n === null || n === '' ? '—' : n;
export const searchMatch = (r: Row, search: string) =>
  !search.trim() || ['name','patient','patient_name','label','subject','event','source','actor_name','encounter','location']
    .some(k => String(r[k] || '').toLowerCase().includes(search.trim().toLowerCase()));
export const opt = (items: string[] = []) => items.map(value => ({ value, label:value }));

export function State({ value, overdue }: { value?: string; overdue?: boolean }) {
  if (!value && !overdue) return <>—</>;
  const color = overdue || ['Failed','Rejected','Suppressed'].includes(value || '') ? 'red' :
    ['Completed','Delivered','Read','Ready'].includes(value || '') ? 'green' :
    ['In Progress','Accepted','Provider Accepted','Scheduled','Unread'].includes(value || '') ? 'blue' : 'gold';
  return <Tag color={color}>{overdue ? '已逾期' : labels[value!] || value}</Tag>;
}

export function useNav(menu: string) {
  const location = useLocation();
  const clinical = useClinical();
  const q = new URLSearchParams(location.search);
  const set = (update: Row, replace = false) => {
    const next = new URLSearchParams(location.search);
    Object.entries(update).forEach(([key,value]) => value ? next.set(key,String(value)) : next.delete(key));
    const path = '/01/' + menu + (next.size ? '?' + next.toString() : '');
    if (replace) history.replace(path);
    else clinical.go(path);
  };
  const go = (path: string, args: Row = {}) => {
    const next = new URLSearchParams();
    Object.entries(args).forEach(([key,value]) => { if (value) next.set(key,String(value)); });
    clinical.go(path + (next.size ? '?' + next.toString() : ''));
  };
  const target = (r: Row, path = r.route) =>
    go(path, {p:r.patient,enc:r.encounter,ep:r.episode,task:path==='/02/02' ? undefined : r.name});
  return { q,set,go,target,clinical };
}

export function Frame({ id,menu,title,at,scope,children,actions,mobile }: {
  id: string; menu: string; title:string; at?:string; scope?:string; children:ReactNode; actions?:ReactNode; mobile?:boolean
}) {
  const [online,setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const fn = () => setOnline(navigator.onLine);
    window.addEventListener('online',fn);
    window.addEventListener('offline',fn);
    return () => { window.removeEventListener('online',fn); window.removeEventListener('offline',fn); };
  },[]);
  return <div className={`v15-frame${mobile?' v15-mobile':''}`} data-workbench-view={id}>
    <div className="v15-title">
      <Typography.Text type="secondary">工作台 / {menu} / {title}</Typography.Text>
      <div><h1>{title}</h1>{at && <Typography.Text type="secondary">{shortDate(at)} {scope}</Typography.Text>}</div>
    </div>
    <div className="v15-content">
      {!online && <Alert type="warning" showIcon title="当前离线" description="请保持页面打开。恢复连接后核对原任务及请求结果，离线时不会提交业务。" />}
      {children}
    </div>
    {!!actions && <div className="v15-footer"><span>{id}</span><Space wrap>{actions}</Space></div>}
  </div>;
}

export function Panel({ title,extra,children }: { title?:string; extra?:ReactNode; children:ReactNode }) {
  return <ProCard className="v15-panel" title={title} extra={extra}>{children}</ProCard>;
}
export function Ribbon({ row }: {row?:Row}) {
  if (!row) return null;
  return <div className="v15-ribbon"><strong>{patient(row)}</strong><span>{visit(row)}</span>
    <span>原业务：{row.name}</span><span>版本：{shortDate(row.version)}</span><State value={row.status} overdue={row.overdue} /></div>;
}
export function Facts({ values }: { values:[string,ReactNode][] }) {
  return <Descriptions size="small" column={{xs:1,sm:2,md:2,lg:2,xl:2,xxl:2}} items={values.map(([label,children],key)=>({key,label,children:val(children)}))}/>;
}
export function Cards({ items }: { items:{title:string; value:ReactNode; note?:ReactNode; onClick?:()=>void}[] }) {
  return <div className="v15-cards">{items.map(({ title,value,note,onClick })=><ProCard key={title}
    className={`v15-metric${onClick?' v15-metric-action':''}`}
    styles={{body:{padding:'13px 16px'}}}>
    <div className="v15-metric-label">{onClick ? <Button type="link" onClick={onClick}>{title}</Button> : title}</div>
    <strong>{val(value)}</strong><div className="v15-metric-note">{note}</div>
  </ProCard>)}</div>;
}
type Column = [string,string,(row:Row)=>ReactNode] | [string,string];
export function Grid({ rows, columns, chosen, choose, checked, check, size=5, onOpen }: {
  rows?:Row[]; columns:Column[]; chosen?:string; choose?:(r:Row)=>void;
  checked?:string[]; check?:(v:string[])=>void; size?:number; onOpen?:(row:Row)=>void;
}) {
  return <ProTable<Row>
    rowKey="name" size="small" search={false} options={false} toolBarRender={false}
    tableAlertRender={false} tableAlertOptionRender={false} dataSource={rows || []}
    columns={columns.map(([title,key,render])=>({title,key,dataIndex:key,render:(_,r)=>render ? render(r) : val(r[key])}))}
    rowSelection={check ? {selectedRowKeys:checked,onChange:(keys)=>check(keys.map(String)),preserveSelectedRowKeys:false} :
      choose ? {type:'radio',selectedRowKeys:chosen?[chosen]:[],onSelect:r=>choose(r)} : undefined}
    rowClassName={r=>r.name===chosen?'v15-selected':''}
    onRow={r=>({onClick:()=>choose?.(r),onDoubleClick:()=>onOpen?.(r)})}
    pagination={{ defaultPageSize:size, pageSizeOptions:[5,10,20,50],showSizeChanger:true,showTotal:n=>`共 ${n} 条`, hideOnSinglePage:!rows?.length }}
    scroll={{x:650}} locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前范围暂无记录" />}}
  />;
}

export function Load({ busy,error,retry,children }: { busy:boolean;error?:string|Error;retry:()=>void;children:ReactNode }) {
  if (busy) return <Panel><Skeleton active paragraph={{rows:6}}/></Panel>;
  if (error instanceof ApiError && error.status===403) return <Result status="403" title="当前范围没有授权" extra={<Button onClick={retry}>重新核对</Button>}/>;
  if (error) return <Alert showIcon type="error" title={typeof error==='string'?error:error.message}
    action={<Button onClick={retry}>重试</Button>}/>;
  return <>{children}</>;
}

export function useRead<T>(load:()=>Promise<T>, keys:any[], enabled=true) {
  const [state,setState] = useState<{busy:boolean;data?:T;error?:Error}>({busy:enabled});
  const [revision,reload] = useState(0);
  useEffect(()=>{
    let active=true;
    if (!enabled) {setState({busy:false});return;}
    setState({busy:true});
    load().then(data=>{if(active)setState({data,busy:false});},
      error=>{if(active)setState({error,busy:false});});
    return ()=>{active=false;};
  },[...keys,enabled,revision]);
  return {...state,reload:()=>reload(x=>x+1)};
}

export function useWrite(user:string, onConflict:()=>void) {
  const { message, modal } = App.useApp();
  const key = 'rehab-v15-pending:'+user;
  const [pending,setPending] = useState<{action:string; id:string}|null>(() => {
    try { return JSON.parse(sessionStorage.getItem(key)||'null'); } catch { return null; }
  });
  const active = useRef(false);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const save = (v:typeof pending) => {
    setPending(v);
    try { if(v) sessionStorage.setItem(key,JSON.stringify(v));else sessionStorage.removeItem(key); } catch {/* storage unavailable */}
  };
  const perform = async (action:string,data:Row,done:(r:Row)=>void) => {
    if(active.current||pending) return;
    active.current=true;setBusy(true);setError('');
    const id=crypto.randomUUID();
    save({action,id});
    try {
      const result=await V('command',{action,request_id:id,data},true);
      save(null);
      done(result);
    } catch(e) {
      if (!(e instanceof ApiError) || e.status!==0 && e.status<500 && e.status!==401) save(null);
      const error=e as Error;
      setError(error.message);
      if(e instanceof ApiError && (e.errorType==='TimestampMismatchError'||e.status===409)) {
        modal.warning({title:'记录已更新',content:'原责任、截止时间或办理状态已变化。请刷新并核对当前记录。',onOk:onConflict});
      }
    } finally {active.current=false;setBusy(false);}
  };
  const recover = async (done:(r:Row,action:string)=>void) => {
    if (!pending || active.current) return;
    active.current=true;setBusy(true);
    try {
      const result=await V('receipt',{action:pending.action,request_id:pending.id});
      if (result) {save(null);setError('');done(result,pending.action);}
      else message.warning('未查到已提交回执。请先刷新核对原记录，再确认是否重新提交。');
    } catch(e) {setError((e as Error).message);}
    finally {active.current=false;setBusy(false);}
  };
  return {busy,error,pending,perform,recover,clear:()=>save(null),clearError:()=>setError('')};
}
export type Writer = ReturnType<typeof useWrite>;
export function WriteFeedback({ writer, recover }: {writer:Writer;recover:(r:Row,action:string)=>void}) {
  return <>
    {writer.pending && !writer.busy && <Alert showIcon type="warning" title="本次操作回执待确认"
      description="先查询原请求结果；未取得回执时，请刷新核对业务记录。"
      action={<Space><Button onClick={()=>writer.recover(recover)}>查询原请求</Button>
        <Button onClick={writer.clear}>已核对，关闭提示</Button></Space>}/>}
    {writer.error && <Alert showIcon closable onClose={writer.clearError} type="error" title={writer.error}/>}
  </>;
}
