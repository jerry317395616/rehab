import { ProForm, ProFormSelect, ProFormTextArea } from '@ant-design/pro-components';
import { App, Alert, Button, Checkbox, Drawer, Empty, Input, Select, Space, Switch, Tabs, Timeline, Typography } from 'antd';
import { useEffect, useState } from 'react';
import type { Row } from '../services/types';
import { Cards, Facts, Frame, Grid, LIVE, Load, Panel, Ribbon, State, V, WriteFeedback,
  clock, labels, opt, patient, searchMatch, shortDate, useNav, useRead, useWrite, visit } from './shared';

const MENU='我的工作台';
const views:Record<string,[string,string]> = {
  today:['01-01-01','今日责任任务'], reminders:['01-01-01','近期提醒与责任事项'],
  detail:['01-01-02','责任任务详情'], trace:['01-01-02','任务来源与处理轨迹'], patients:['01-01-03','我的患者'],
  unfinished:['01-01-04','未完成事项与催办'], transfer:['01-01-05','转交任务确认'],
  transferCheck:['01-01-05','转交范围与责任交接核对'], layout:['01-01-06','工作台岗位与布局'],
  mobile:['01-01-07','我的床旁任务'], bedside:['01-01-07','处理前核对'],
  receipt:['01-01-08','催办送达回执'], waiting:['01-01-09','转交等待接收'],
};
const defaults = {cards:['tasks','unfinished','patients','workload'],hidden:['workload'],company:'',department:'',window:'today',order:'due'};
const cards:Record<string,[string,string]> = {
  tasks:['责任任务','今日评估、治疗与协作'],unfinished:['未完成事项','逾期、待补与待接收'],
  patients:['我的患者','本人责任患者'],workload:['工作量','本人完成的责任任务'],
};
const patientCols: Parameters<typeof Grid>[0]['columns'] = [
  ['患者 / 患者号','patient',patient],['就诊 / 疗程','encounter',visit],['位置','location'],
  ['今日安排','label'],['责任人','actor_name'],
];

export function AssessmentHandoff({ name,user, standalone=false }: {name:string;user:string;standalone?:boolean}) {
  const { message }=App.useApp();
  const nav=useNav('01');
  const detail=useRead(()=>V('transfer_detail',{name}),[name],!!name);
  const [confirmed,setConfirmed]=useState(false);
  const writer=useWrite(user,detail.reload);
  const r=detail.data;
  const task=r?.task;
  useEffect(()=>setConfirmed(false),[name,r?.state]);
  const finish=()=>{detail.reload();message.success('接收回执已保存');};
  const acts=<><Button type="primary" disabled={!r||standalone} onClick={()=>nav.go('/04/04',{assessment_transfer:name,p:task?.patient,enc:task?.encounter,ep:task?.episode})}>查看交接</Button>
    <Button onClick={()=>standalone?nav.go('/01/01',{view:'waiting',transfer:name}):nav.set({view:'today',transfer:''})}>返回任务</Button></>;
  const body=<Load {...detail} retry={detail.reload}>
    <WriteFeedback writer={writer} recover={finish}/>
    {r && <>
      <Ribbon row={task}/>
      <Alert showIcon type={r.changed&&r.state==='Pending'?'warning':'info'}
        title={r.state==='Pending' ? (r.changed?'原任务版本已变化，请核对原任务。':'转交申请等待接收，原责任人继续负责。') :
          r.state==='Accepted'?'交接结果已登记，临床任务按原进度办理。':'原版本已失效，请核对最新任务及责任人。'}/>
      <div className="v15-split">
        <Panel title="转交办理轨迹"><Timeline items={[
          {children:<>{shortDate(task.created)}　原责任任务建立</>},
          {children:<>{shortDate(r.at)}　{r.sender}提交转交申请</>},
          {color:r.state==='Accepted'?'green':'gold',children:r.state==='Accepted'?'接收人确认，责任已更新':r.state==='Pending'?'等待本人接收':'原版本失效，保留原交接记录'},
        ]}/></Panel>
        <Panel title="当前对象与办理条件"><Facts values={[
          ['原业务编号',task.name],['当前责任人',task.actor_name],['原责任人',r.from_name],['接收人',r.receiver],
          ['原截止时间',shortDate(task.due)],['转交原因',r.reason],['交接状态',<State value={r.state}/>],
          ['业务状态',<State value={task.status}/>],
        ]}/>
        {r.can_receive && <Space wrap><Checkbox checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}>已核对患者、任务和本人责任</Checkbox>
          <Button type="primary" disabled={!confirmed||r.changed||!!writer.pending} loading={writer.busy}
            onClick={()=>writer.perform('receive',{name,version:task.version,confirmed},finish)}>确认接收</Button></Space>}
        </Panel>
      </div>
    </>}
  </Load>;
  if(standalone) return <Panel title="评估任务交接" extra={acts}>{body}</Panel>;
  return <Frame id="01-01-09" menu={MENU} title="转交等待接收" at={r?.at} actions={acts}>{body}</Frame>;
}

export function Personal({ user, options }: { user:string;options:Row }) {
  const nav=useNav('01');
  const {message,modal}=App.useApp();
  const view=views[nav.q.get('view')||''] ? nav.q.get('view')! : 'today';
  const [id,title]=views[view]!;
  const today=options.now.slice(0,10);
  const role=nav.q.get('role')||options.roles?.[0]?.value||'';
  const day=nav.q.get('day')||today;
  const company=nav.q.get('company')||'';
  const department=nav.q.get('department')||'';
  const search=nav.q.get('search')||'';
  const [draftSearch,changeSearch]=useState(search);
  useEffect(()=>changeSearch(search),[search]);
  const tab=nav.q.get('tab')||'all';
  const data=useRead(()=>V('personal',{role,day,company,department}),[role,day,company,department],!!role);
  const rows:Row[]=data.data?.rows||[];
  const unfinished:Row[]=data.data?.unfinished||[];
  const patients:Row[]=data.data?.patients||[];
  const reminders:Row[]=data.data?.reminders||[];
  const transfers:Row[]=data.data?.transfers||[];
  const handoffs:Row[]=data.data?.handoffs||[];
  const filtered=[...(view==='unfinished'?unfinished:view==='patients'?patients:view==='reminders'?reminders:rows)]
    .filter(r=>searchMatch(r,search))
    .filter(r=>tab==='all'||(tab==='pending'?LIVE.includes(r.status):tab==='done'?r.status==='Completed':
      tab==='overdue'?r.overdue:tab==='inpatient'?r.care==='Inpatient':tab==='outpatient'?r.care==='Outpatient':r.kind===tab))
    .sort((a,b)=>['today','unfinished','mobile'].includes(view)?String(a[data.data?.layout?.order||'due']||'').localeCompare(String(b[data.data?.layout?.order||'due']||'')):0);
  const selection=nav.q.get('item');
  const current=filtered.find(r=>r.name===selection)||filtered[0];
  const taskId=nav.q.get('task')||'';
  const kind=nav.q.get('kind')||'assessment';
  const taskOpen=['detail','trace','transfer','transferCheck','bedside'].includes(view);
  const detail=useRead(()=>V('task',{kind,name:taskId}),[kind,taskId],taskOpen&&!!taskId);
  const task=detail.data;
  const [receiverSearch,setReceiverSearch]=useState('');
  const [candidateQuery,setCandidateQuery]=useState('');
  useEffect(()=>{const timer=window.setTimeout(()=>setCandidateQuery(receiverSearch),240);return ()=>window.clearTimeout(timer);},[receiverSearch]);
  const candidates=useRead(()=>V<Row[]>('candidates',{name:taskId,version:task?.version,search:candidateQuery}),[taskId,task?.version,candidateQuery],!!task&&candidateQuery.length>=2&&['transfer','transferCheck'].includes(view));
  const receiptId=nav.q.get('message')||'';
  const receipt=useRead(()=>V('message',{name:receiptId,sender:1}),[receiptId],view==='receipt'&&!!receiptId);
  const [verifying,setVerifying]=useState(false);
  const [confirmed,setConfirmed]=useState(false);
  const [receiver,setReceiver]=useState('');
  const [reason,setReason]=useState('');
  const [notify,setNotify]=useState(true);
  const [settings,setSettings]=useState<Row>(defaults);
  const [transferPreview,setTransferPreview]=useState<string>();
  const [baseLayout,setBaseLayout]=useState('');
  useEffect(()=>{
    if (view==='layout'&&data.data) {setSettings(data.data.layout);setBaseLayout(data.data.layout_version);}
  },[view,data.data]);
  useEffect(()=>{
    setConfirmed(false);
    if (!['transfer','transferCheck'].includes(view)) {setReceiver('');setReceiverSearch('');setReason('');setNotify(true);setTransferPreview(undefined);}
  },[taskId,view]);
  useEffect(()=>{
    if (!data.data || nav.q.get('defaults')) return;
    const s=data.data.layout;
    const yesterday=new Date(Date.parse(today+'T00:00:00Z')-86400000).toISOString().slice(0,10);
    nav.set({defaults:'1',company:company||s.company,department:department||s.department,
      day:nav.q.get('day')||(s.window==='yesterday'?yesterday:today)},true);
  },[data.data]);
  const refresh=()=>{data.reload();detail.reload();candidates.reload();receipt.reload();};
  const writer=useWrite(user,refresh);
  const move=(v:string,extra:Row={})=>nav.set({view:v,tab:'',...extra});
  const open=(r:Row,v='detail')=>move(v,{task:r.name,kind:r.kind,origin:view==='unfinished'?'unfinished':view==='reminders'?'reminders':'today'});
  const back=()=>move(nav.q.get('origin')||'today',{task:'',kind:''});
  const confirmNudge=(r:Row)=>modal.confirm({title:'发送催办',content:`${r.label} · ${r.actor_name}。原截止时间 ${shortDate(r.due)} 保持不变。`,
    onOk:()=>writer.perform('nudge',{kind:r.kind,name:r.name,version:r.version,confirmed:true},r=>done(r,'nudge'))});
  const done=(r:Row,action:string)=>{
    refresh();nav.clinical.setDirty(false);
    if(action==='transfer')move('waiting',{transfer:r.name});
    if(action==='nudge')move('receipt',{message:r.name});
    if(action==='layout'){message.success('个人岗位布局已保存');move('today');}
  };
  const start=async(r:Row,bedside=false)=>{
    setVerifying(true);
    try{
      const result=await V('verify',{kind:r.kind,name:r.name,version:r.version,bedside:bedside?1:0,confirmed:confirmed?1:0});
      nav.target(result);
    }catch(e){modal.warning({title:'暂不能开始原任务',content:(e as Error).message,onOk:refresh});}
    finally{setVerifying(false);}
  };
  const checkReceiver=async()=>{
    if(!task||!receiver)return;
    setVerifying(true);
    try{await V('candidates',{name:task.name,version:task.version,receiver});setTransferPreview(receiver);move('transferCheck');}
    catch(e){message.error((e as Error).message);}
    finally{setVerifying(false);}
  };
  const sendTransfer=()=>{
    if(!task||!confirmed||!receiver||!reason.trim())return;
    writer.perform('transfer',{name:task.name,version:task.version,receiver,reason,notify,confirmed},r=>done(r,'transfer'));
  };
  const sourceStart = task ? <Button type="primary" loading={verifying} disabled={!task.can_start||!!task.issue}
    onClick={()=>start(task)}>{task.kind==='assessment'?'开始评估':'进入执行'}</Button> : null;
  if(view==='waiting') return <AssessmentHandoff name={nav.q.get('transfer')||''} user={user}/>;
  const scope=[company,department].filter(Boolean).join(' / ');
  const roleFilter=<Select aria-label="当前岗位" value={role||undefined} options={options.roles||[]} onChange={value=>move('today',{role:value,defaults:'',item:'',company:'',department:''})}/>;
  const searchBar=<div className="v15-toolbar">
    <Input.Search allowClear aria-label="查询任务" placeholder="患者姓名 / 患者号 / 任务编号" value={draftSearch} onChange={e=>changeSearch(e.target.value)} onSearch={value=>nav.set({search:value,item:''})}/>
    {roleFilter}
    <Input type="date" aria-label="业务日期" value={day} max={today} onChange={e=>e.target.value&&nav.set({day:e.target.value,item:''})}/>
    <Select allowClear placeholder="全部院区" aria-label="院区" options={opt(options.companies)} value={company||undefined} onChange={v=>nav.set({company:v,item:''})}/>
    <Select allowClear placeholder="全部科室" aria-label="科室" options={opt(options.departments)} value={department||undefined} onChange={v=>nav.set({department:v,item:''})}/>
    <Button onClick={()=>nav.set({search:'',day:today,tab:'',company:'',department:'',item:''})}>重置</Button>
    <Button onClick={refresh}>刷新</Button>
  </div>;
  const metrics=<Cards items={[
    {title:'今日评估',value:rows.filter(r=>r.kind==='assessment').length,note:'按评估任务到期日',onClick:()=>move('today',{tab:'assessment'})},
    {title:'今日治疗',value:rows.filter(r=>r.kind==='treatment').length,note:'按原治疗预约',onClick:()=>move('today',{tab:'treatment'})},
    {title:'协作任务',value:transfers.length+handoffs.length,note:'评估转交与治疗交接'},
    {title:'历史未完成',value:unfinished.length,note:`逾期 ${unfinished.filter(r=>r.overdue).length} 项`,onClick:()=>move('unfinished')},
  ]}/>;
  const taskCols:Parameters<typeof Grid>[0]['columns']=[
    ['安排','at',r=>clock(r.at)==='—'?r.at:clock(r.at)],['患者 / 位置','patient',r=><>{patient(r)} / {r.location}</>],
    ['任务 / 编号','label',r=><>{r.label} · {r.name}</>],['截止','due',r=>shortDate(r.due)],
    ['业务状态','status',r=><State value={r.status} overdue={r.overdue}/>],
    ['操作','open',r=><Button type="link" onClick={()=>open(r)}>查看任务</Button>],
  ];
  const taskGrid=<Grid rows={filtered} columns={taskCols} chosen={current?.name} choose={r=>nav.set({item:r.name},true)} onOpen={open}/>;
  const tabs=(items:[string,string][]) => <Tabs activeKey={tab} onChange={key=>nav.set({tab:key,item:''})} items={items.map(([key,label])=>({key,label}))}/>;
  const boardActions=<>
    <Button type="primary" disabled={!current} onClick={()=>current&&open(view==='reminders'?current.task:current)}>查看任务</Button>
    <Button onClick={()=>move('patients')}>我的患者</Button><Button onClick={()=>move('unfinished')}>未完成事项</Button>
    <Button onClick={()=>move('layout')}>调整工作台</Button><Button onClick={()=>move('mobile')}>移动端待办</Button>
  </>;
  const todayPanels:Record<string,any>={
    tasks:<Panel title="今日责任任务" extra={<TagCount n={rows.length}/>}>
      {tabs([['all',`全部 ${rows.length}`],['assessment','评估'],['treatment','治疗'],...(role==='Rehab Nurse'?[['nursing','护理'] as [string,string]]:[]),['pending','待办理'],['done','已完成']])}{taskGrid}</Panel>,
    unfinished:<Panel title="未完成事项" extra={<Button type="link" onClick={()=>move('unfinished')}>查看详情</Button>}>
      {unfinished.length ? <Facts values={unfinished.slice(0,3).map(r=>[r.label,<Button key={r.name} type="link" onClick={()=>open(r)}>{shortDate(r.due)} · {labels[r.status]}</Button>])}/> : <Typography.Text type="secondary">暂无历史未完成事项</Typography.Text>}
    </Panel>,
    patients:<Panel title="我的患者" extra={<Button type="link" onClick={()=>move('patients')}>查看患者</Button>}>
      <Typography.Text>当前责任患者 {patients.length} 人</Typography.Text></Panel>,
    workload:<Panel title="工作量"><Facts values={ [['已完成评估',rows.filter(r=>r.kind==='assessment'&&r.status==='Completed').length],['已完成治疗',rows.filter(r=>r.kind==='treatment'&&r.status==='Completed').length]] }/></Panel>,
  };
  const taskFacts=task && <Facts values={[
    ['原业务',task.name],['患者 / 就诊 / 疗程',visit(task)],['当前责任人',task.actor_name],['原截止时间',shortDate(task.due)],
    ['任务版本',task.version],['原业务状态',<State value={task.status}/>],
  ]}/>;
  const write=<WriteFeedback writer={writer} recover={done}/>;
  const titleAt=task?.version||receipt.data?.at||day;
  const updateSettings=(x:Row)=>{setSettings(s=>({...s,...x}));nav.clinical.setDirty(true);};
  const moveCard=(i:number,delta:number)=>{
    const order=[...settings.cards];
    [order[i],order[i+delta]]=[order[i+delta],order[i]];
    updateSettings({cards:order});
  };
  if(!role)return <Frame id={id} menu={MENU} title={title}><Empty description="当前账号没有可用的个人工作台岗位" /></Frame>;
  return <Frame id={id} menu={MENU} title={title} at={titleAt} scope={scope} mobile={['mobile','bedside'].includes(view)}
    actions={
      view==='today'||view==='reminders'?boardActions:
      view==='patients'?<><Button type="primary" disabled={!current} onClick={()=>current&&nav.target(current,'/02/02')}>全景档案</Button><Button onClick={()=>move('today')}>返回任务</Button></>:
      view==='unfinished'?<><Button type="primary" disabled={!current} onClick={()=>current&&start(current)}>处理原任务</Button>
        <Button disabled={!current||!!writer.pending} onClick={()=>current&&confirmNudge(current)}>发送催办</Button><Button onClick={()=>move('today')}>返回工作台</Button></>:
      view==='trace'?<>{sourceStart}<Button disabled={!task?.can_transfer} onClick={()=>move('transfer')}>转交任务</Button><Button onClick={back}>返回待办</Button></>:
      view==='layout'?<><Button type="primary" loading={writer.busy} disabled={!!writer.pending} onClick={()=>writer.perform('layout',{role,settings,version:baseLayout},r=>done(r,'layout'))}>保存布局</Button>
        <Button onClick={()=>modal.confirm({title:'恢复岗位默认',content:'默认排列将覆盖此岗位的个人设置。取消会保留当前设置。',
          onOk:()=>writer.perform('layout',{role,settings:defaults,version:baseLayout},r=>{setSettings(defaults);setBaseLayout(r.version);nav.clinical.setDirty(false);message.success('已恢复岗位默认');})})}>恢复岗位默认</Button></>:
      view==='mobile'||view==='bedside'?<><Button type="primary" loading={verifying} disabled={view==='mobile'?!current:!task||!confirmed||!task.can_start||!task.episode} onClick={()=>view==='mobile'?current&&open(current,'bedside'):task&&start(task,true)}>{view==='mobile'?'开始床旁评估':'确认后开始床旁评估'}</Button>
        <Button disabled={!(task||current)} onClick={()=>{const r=task||current;if(r)nav.target(r,'/02/02');}}>完整档案</Button><Button onClick={()=>move('today')}>返回工作台</Button></>:
      view==='receipt'?<><Button onClick={()=>move('unfinished')}>返回未完成事项</Button><Button type="primary" onClick={()=>nav.go('/01/03',{view:'detail',msg:receiptId,sender:1})}>查看消息回执</Button></>:undefined
    }>
    {write}
    {['today','reminders','patients','unfinished','mobile'].includes(view)&&<Load {...data} retry={data.reload}>
      {!!data.data?.unavailable?.length&&<Alert showIcon type="warning" title="部分任务来源不可用，请核对当前岗位授权后刷新。"/>}
      {view==='today'&&<>{searchBar}{metrics}<div className="v15-split"><div className="v15-stack">
        {(data.data?.layout?.cards||defaults.cards).filter((x:string)=>!(data.data?.layout?.hidden||defaults.hidden).includes(x)).map((x:string)=><div key={x}>{todayPanels[x]}</div>)}
      </div><div className="v15-stack">
        <Panel title="今日协作动态" extra={<Button type="link" onClick={()=>move('reminders')}>近期提醒</Button>}>
          {transfers.length+handoffs.length?<Timeline items={[
            ...transfers.map(r=>({children:<Button type="link" onClick={()=>move('waiting',{transfer:r.name})}>{r.task.label} · {r.receiver}待接收</Button>})),
            ...handoffs.map(r=>({children:<Button type="link" onClick={()=>nav.go('/04/04',{task:r.task,transfer:r.name,p:r.patient,enc:r.encounter,ep:r.episode})}>{r.label} · {r.receiver} · <State value={r.state}/></Button>})),
          ]}/>:
            <Typography.Text type="secondary">暂无等待接收的转交</Typography.Text>}
        </Panel>
        <Panel title="快捷办理"><Space wrap><Button onClick={()=>move('patients')}>我的患者</Button><Button onClick={()=>move('unfinished')}>未完成事项</Button>
          <Button onClick={()=>move('reminders')}>近期提醒与责任事项</Button><Button onClick={()=>nav.go('/01/03')}>消息中心</Button></Space></Panel>
      </div></div></>}
      {view==='reminders'&&<>{metrics}<div className="v15-split"><Panel title="本人近期提醒">
        <Grid rows={filtered} chosen={current?.name} choose={r=>nav.set({item:r.name},true)} columns={[
          ['时间','at',r=>clock(r.at)],['类型','type'],['提醒内容','subject'],['关联任务','source'],['业务状态','status',r=><State value={r.status}/>],
        ]}/></Panel><Panel title="当前任务与办理条件">{current&&<Facts values={[
          ['当前任务',current.source],['接收人',current.recipient],['原任务状态',<State value={current.status}/>],['送达',<State value={current.delivery}/>],
        ]}/>}</Panel></div><Alert type="info" showIcon title="查看提醒、标记已读或签到不代表完成原业务。"/></>}
      {view==='patients'&&<>{tabs([['all','当前在治'],['inpatient','住院患者'],['outpatient','门诊患者']])}{searchBar}
        <Panel title="本人责任患者"><Grid rows={filtered} size={20} columns={[...patientCols,
          ['操作','open',r=><Button type="link" onClick={()=>nav.target(r,'/02/02')}>打开档案</Button>]]}
          chosen={current?.name} choose={r=>nav.set({item:r.name},true)}/></Panel></>}
      {view==='unfinished'&&<><Alert type="warning" showIcon title="催办保留原截止时间，只登记通知回执。短时间内重复催办会合并。"/>
        {tabs([['all',`全部未完成 ${unfinished.length}`],['overdue','逾期'],['assessment','待评估'],['treatment','待执行']])}
        <Panel title="未完成事项">{taskGrid}</Panel>
        <Panel title="所选事项催办">{current&&<Facts values={[
          ['当前事项',current.label+' / '+current.name],['责任人 / 接收人',current.actor_name],
          ['原截止时间',shortDate(current.due)],['业务状态',<State value={current.status}/>]]}/>}</Panel>
      </>}
      {view==='mobile'&&<><Alert showIcon type="info" title="院内任务已同步"/><Input.Search aria-label="查询床旁任务" placeholder="患者姓名 / 床号 / 任务编号" value={draftSearch} onChange={e=>changeSearch(e.target.value)} onSearch={value=>nav.set({search:value})}/>
        {tabs([['all','全部'],['pending','待处理'],['assessment','评估'],['done','已完成']])}
        {!filtered.length&&<Empty description="暂无床旁任务"/>}
        {filtered.map(r=><button className={`v15-touch-task${r.name===current?.name?' is-current':''}`} key={r.name} onClick={()=>nav.set({item:r.name},true)}>
          <span><strong>{patient(r)}</strong>　{r.location}</span><State value={r.status}/><b>{r.label}</b><small>{r.at}　截止 {shortDate(r.due)}</small><small>{r.name}</small>
        </button>)}</>}
    </Load>}
    {taskOpen&&<Load {...detail} retry={detail.reload}>
      {!task?<Empty description="请先选择原任务"/>:<><Ribbon row={task}/>
        {view==='trace'&&<><Alert showIcon type="info" title="查看轨迹不会改变原业务状态，原责任记录永久保留。"/>
          <div className="v15-split"><Panel title="责任任务轨迹"><Timeline items={task.history.map((r:Row)=>({children:<>{shortDate(r.at)}　{r.label}　{r.actor}</>}))}/></Panel>
            <Panel title="当前对象与办理条件">{taskFacts}</Panel></div></>}
        {view==='bedside'&&<><Panel title="核对患者身份"><Facts values={ [['患者',patient(task)],['位置',task.location],['就诊与疗程',visit(task)]] }/></Panel>
          <Panel title={task.label}>{taskFacts}</Panel>
          <Alert showIcon type={task.episode?'info':'warning'} title={task.episode?'请核对本人责任、患者、就诊与疗程':'未匹配有效疗程，请先核对患者档案'}/>
          <Checkbox checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}>我已核对现场患者身份及本次任务</Checkbox></>}
        {['detail','transfer','transferCheck'].includes(view)&&<Panel title="任务责任与办理条件">{taskFacts}</Panel>}
        {view==='detail'&&<Drawer title="责任任务详情" width="min(740px, 100vw)" open onClose={back}
          footer={<div className="v15-drawer-actions">{sourceStart}<Button disabled={!task.can_transfer} onClick={()=>move('transfer')}>转交任务</Button>
            <Button onClick={back}>返回待办</Button></div>}>
          <Ribbon row={task}/><Panel title="任务责任与办理条件">{taskFacts}</Panel>
          <Alert type="info" showIcon title="开始只进入原业务；评估完成以原业务提交为准。"/>
          <Button type="link" onClick={()=>move('trace')}>任务来源与处理轨迹</Button>
        </Drawer>}
        {view==='transfer'&&<Drawer title="转交任务确认" width="min(740px, 100vw)" open onClose={()=>move('detail')}
          footer={<div className="v15-drawer-actions"><Button loading={verifying} disabled={!receiver||!reason.trim()} onClick={checkReceiver}>核对转交范围</Button>
            <Button type="primary" disabled={!receiver||!confirmed||!reason.trim()||!!writer.pending} loading={writer.busy} onClick={sendTransfer}>确认转交</Button>
            <Button onClick={()=>move('detail')}>取消</Button></div>}>
          {write}<Ribbon row={task}/>
          <ProForm submitter={false}>
            <ProFormSelect label="拟接收人" required fieldProps={{value:receiver||undefined,onChange:setReceiver,loading:candidates.busy,
              options:candidates.data||[],showSearch:true,filterOption:false,onSearch:setReceiverSearch,
              placeholder:'输入至少两个字符查询授权接收人',notFoundContent:receiverSearch.length<2?'输入姓名或账号查询':'没有匹配的授权接收人'}}/>
            <ProFormTextArea label="转交原因" required fieldProps={{value:reason,onChange:e=>setReason(e.target.value),maxLength:1000,showCount:true}}/>
          </ProForm>
          {candidates.error&&<Alert type="error" showIcon title={candidates.error.message}/>}
          <Checkbox checked={notify} onChange={e=>setNotify(e.target.checked)}>发送院内转交通知</Checkbox>
          <p><Checkbox checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}>已核对接收人、患者范围及原截止时间</Checkbox></p>
          <Panel title="提交前资格核验">{taskFacts}</Panel><Alert type="info" showIcon title="接收成功前原责任人继续负责；原截止时间不变。"/>
        </Drawer>}
        {view==='transferCheck'&&<><Alert type="info" showIcon title="接收后才更新责任人，原任务、截止时间及历史保持可查。"/>
          <div className="v15-split"><Panel title="转交前后对照"><Facts values={[
            ['当前责任人',task.actor_name],['接收人',candidates.data?.find(r=>r.value===transferPreview)?.label||'未核对'],
            ['原任务',task.name],['原截止',shortDate(task.due)],
          ]}/></Panel><Panel title="本次变更与确认"><Facts values={ [['转交原因',reason],['患者及疗程',visit(task)]] }/>
          <Checkbox checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}>已核对转交范围及责任交接条件</Checkbox></Panel></div>
          <div className="v15-inline-actions"><Button type="primary" disabled={!confirmed||!transferPreview||!reason.trim()||!!writer.pending} loading={writer.busy} onClick={sendTransfer}>确认转交</Button><Button onClick={()=>move('transfer')}>返回转交确认</Button></div></>}
      </>}
    </Load>}
    {view==='layout'&&<Load {...data} retry={data.reload}><Alert showIcon type="info" title="布局仅影响当前岗位的本人显示，责任任务和未完成事项必须保留。"/>
      <div className="v15-split v15-split-settings">
        <Panel title="默认岗位与查询范围"><div className="v15-form-grid">
          <label>当前岗位{roleFilter}</label><label>默认院区<Select allowClear value={settings.company||undefined} options={opt(options.companies)} onChange={v=>updateSettings({company:v||''})}/></label>
          <label>默认科室<Select allowClear value={settings.department||undefined} options={opt(options.departments)} onChange={v=>updateSettings({department:v||''})}/></label>
          <label>默认日期<Select value={settings.window} options={[{value:'today',label:'今日'},{value:'yesterday',label:'昨日'}]} onChange={v=>updateSettings({window:v})}/></label>
          <label>排序方式<Select value={settings.order} options={[{value:'due',label:'优先截止时间'},{value:'created',label:'任务建立时间'}]} onChange={v=>updateSettings({order:v})}/></label>
        </div></Panel>
        <Panel title="工作台卡片与显示顺序">{settings.cards.map((key:string,i:number)=>
          <div className="v15-layout-row" key={key}><div><b>{cards[key]?.[0]}</b><div>{cards[key]?.[1]}</div></div>
            <Space><Switch aria-label={cards[key]?.[0]} checked={!settings.hidden.includes(key)} disabled={['tasks','unfinished'].includes(key)}
              onChange={show=>updateSettings({hidden:show?settings.hidden.filter((v:string)=>v!==key):[...settings.hidden,key]})}/>
              <Button aria-label={cards[key]?.[0]+'上移'} disabled={i===0} onClick={()=>moveCard(i,-1)}>↑</Button>
              <Button aria-label={cards[key]?.[0]+'下移'} disabled={i===settings.cards.length-1} onClick={()=>moveCard(i,1)}>↓</Button></Space>
          </div>)}</Panel>
      </div></Load>}
    {view==='receipt'&&<Load {...receipt} retry={receipt.reload}>{receipt.data&&<>
      <Ribbon row={receipt.data.task}/>
      <Alert type="success" showIcon title="催办送达回执" description="院内消息已保存。原任务的截止时间与办理状态保持独立。"/>
      <div className="v15-split"><Panel title="催办与业务分离记录"><Grid rows={receipt.data.attempts}
        columns={[['时间','at',r=>shortDate(r.at)],['渠道','channel'],['尝试编号','name'],['结果','status',r=><State value={r.status}/>]]}/></Panel>
        <Panel title="当前对象与办理条件"><Facts values={[
          ['接收人',receipt.data.recipient],['消息编号',receipt.data.name],['阅读',receipt.data.read_at?'已读':'未读'],
          ['原任务',receipt.data.source],['业务状态',<State value={receipt.data.status}/>],
        ]}/></Panel></div>
    </>}</Load>}
  </Frame>;
}

function TagCount({n}:{n:number}) {return <Typography.Text type="secondary">今日 {n} 项</Typography.Text>;}
