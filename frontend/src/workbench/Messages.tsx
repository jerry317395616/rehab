import { ProForm, ProFormTextArea } from '@ant-design/pro-components';
import { Alert, App, Button, Checkbox, Drawer, Empty, Input, Select, Space, Steps, Tabs, Timeline, Typography } from 'antd';
import { useEffect, useState } from 'react';
import type { Row } from '../services/types';
import { Cards,Facts,Frame,Grid,Load,Panel,Ribbon,State,V,WriteFeedback,clock,opt,patient,searchMatch,shortDate,useNav,useRead,useWrite } from './shared';

const MENU='消息中心';
const views:Record<string,[string,string]>={
  inbox:['01-03-01','消息收件箱'],detail:['01-03-02','提醒详情与业务跳转'],trace:['01-03-02','提醒触达与原任务状态'],
  batch:['01-03-03','批量阅读确认'],records:['01-03-04','消息处理记录'],
  failures:['01-03-05','推送失败与重试预览'],channel:['01-03-06','渠道回执与去重证据'],result:['01-03-07','补发核验与送达结果'],
};
const blocked=['Completed','Cancelled','Withdrawn','Rejected'];
const businessState=(m:Row)=>m.task?.status||m.status;

export function Messages({user,options}:{user:string;options:Row}) {
  const nav=useNav('03');
  const {message}=App.useApp();
  const view=views[nav.q.get('view')||''] ? nav.q.get('view')! : 'inbox';
  const [id,title]=views[view]!;
  const isOps=['failures','channel','result'].includes(view);
  const day=nav.q.get('day')||'';
  const company=nav.q.get('company')||options.companies?.[0]||'';
  const dept=nav.q.get('department')||options.departments?.[0]||'';
  const search=nav.q.get('search')||'';
  const [input,setInput]=useState(search);
  useEffect(()=>setInput(search),[search]);
  const tab=nav.q.get('tab')||'all';
  const type=nav.q.get('type')||'';
  const selectedId=nav.q.get('msg')||'';
  const attemptId=nav.q.get('attempt')||'';
  const rows=useRead(()=>V<Row[]>('inbox',{day}),[day],!isOps);
  const detail=useRead(()=>V('message',{name:selectedId,sender:nav.q.get('sender')||'0'}),[selectedId,nav.q.get('sender')],!!selectedId&&['detail','trace'].includes(view));
  const failure=useRead(()=>V<Row[]>('failures',{company,department:dept}),[company,dept],!!(options.message_ops&&company&&dept&&view==='failures'));
  const attempt=useRead(()=>V('channel',{name:attemptId}),[attemptId],!!(options.message_ops&&attemptId&&['channel','result'].includes(view)));
  const [checked,setChecked]=useState<string[]>([]);
  const [confirmed,setConfirmed]=useState(false);
  const [reason,setReason]=useState('');
  const [receipt,setReceipt]=useState<Row>();
  const [batchResult,setBatchResult]=useState<Row[]>();
  useEffect(()=>{setConfirmed(false);if(view==='failures')setReason('');},[view,attemptId]);
  useEffect(()=>setChecked([]),[day,search,type,tab]);
  const refresh=()=>{rows.reload();detail.reload();failure.reload();attempt.reload();};
  const writer=useWrite(user,refresh);
  const all=rows.data||[];
  const displayed=all.filter(m=>searchMatch(m,search)&&(!type||m.type===type)&&(
    tab==='all'||(tab==='unread'?!m.read_at:tab==='open'?!blocked.includes(businessState(m)):!!m.read_at)));
  const current=displayed.find(r=>r.name===selectedId)||displayed.find(r=>r.name===checked[0])||displayed[0];
  const currentAttempt=(failure.data||[]).find(r=>r.name===attemptId)||failure.data?.[0];
  const detailValue=detail.data;
  const channel=attempt.data;
  const sent=receipt||(channel?.retry||[]).at(-1);
  const move=(v:string, extra:Row={})=>nav.set({view:v,...extra});
  const back=()=>move('inbox',{sender:'',msg:''});
  const open=(r:Row)=>{
    move('detail',{msg:r.name,sender:''});
    if(!r.read_at&&!writer.pending)writer.perform('read',{ids:[r.name],confirmed:true},refresh);
  };
  const actions=(r:Row)=>{
    if(r.assessment_transfer){nav.go('/01/01',{view:'waiting',transfer:r.assessment_transfer});return;}
    if(r.transfer){nav.go('/04/04',{transfer:r.transfer,task:r.source,p:r.patient,enc:r.task?.encounter,ep:r.task?.episode});return;}
    if(r.task)nav.target(r.task);
    else if(r.target)nav.go(r.target.path,{p:r.target.patient,enc:r.target.encounter});
  };
  const done=(r:Row,action:string)=>{
    refresh();
    if(action==='read') {
      setBatchResult(r.items);setChecked([]);setConfirmed(false);
      message.success('阅读结果已登记');
      if(view==='batch')move('records',{tab:'all'});
    }
    if(action==='retry'){
      setReceipt(r);move('result');
    }
  };
  const sendRead=(ids:string[])=>writer.perform('read',{ids,confirmed:true},r=>done(r,'read'));
  const retry=()=>attemptId&&writer.perform('retry',{name:attemptId,version:channel?.version,reason,confirmed},r=>done(r,'retry'));
  const write=<WriteFeedback writer={writer} recover={done}/>;
  const failureToolbar=<div className="v15-toolbar">
    <Select aria-label="消息运维院区" value={company||undefined} options={opt(options.companies)} onChange={v=>move('failures',{company:v,attempt:''})}/>
    <Select aria-label="消息运维科室" value={dept||undefined} options={opt(options.departments)} onChange={v=>move('failures',{department:v,attempt:''})}/>
    <Button onClick={refresh}>刷新回执</Button>
  </div>;
  const selectedBatch=all.filter(r=>checked.includes(r.name));
  const byEvent=Array.from(new Map(all.slice().reverse().map(r=>[r.event,r])).values()).reverse();
  const process=byEvent.find(r=>r.name===selectedId)||byEvent[0];
  const messageCols:Parameters<typeof Grid>[0]['columns']=[
    ['时间','at',r=>clock(r.at)],['类型','type'],['患者','patient',patient],['主题 / 消息编号','subject',r=><>{r.subject}<br/><small>{r.name}</small></>],
    ['阅读','read_at',r=><State value={r.read_at?'Read':'Unread'}/>],['业务状态','status',r=><State value={businessState(r)}/>],
    ['操作','open',r=><Button type="link" onClick={()=>open(r)}>查看</Button>],
  ];
  const attemptCols:Parameters<typeof Grid>[0]['columns']=[
    ['时间','at',r=>shortDate(r.at)],['渠道','channel'],['尝试 / 回执','name'],['渠道状态','status',r=><State value={r.status}/>],
  ];
  const hasTarget=!!(detailValue?.task||detailValue?.transfer||detailValue?.assessment_transfer||detailValue?.target);
  return <Frame id={id} menu={MENU} title={title} at={detailValue?.at||options.now}
    actions={view==='inbox'?<>
      <Button type="primary" disabled={!current} onClick={()=>current&&open(current)}>查看消息</Button>
      <Button disabled={!checked.length} onClick={()=>move('batch')}>批量已读</Button>
      <Button onClick={()=>move('records',{tab:'all'})}>消息处理记录</Button>
      <Button disabled={!options.message_ops} onClick={()=>move('failures',{attempt:''})}>失败队列</Button></>:
      ['detail','trace'].includes(view)?<><Button type="primary" disabled={!hasTarget} onClick={()=>detailValue&&actions(detailValue)}>
        {detailValue?.assessment_transfer||detailValue?.transfer?'查看交接':detailValue?.task?.kind==='assessment'?'处理评估':'处理原任务'}</Button>
        <Button disabled={detailValue?.task?.kind!=='assessment'||!detailValue?.task} onClick={()=>detailValue?.task&&nav.go('/01/01',{view:'detail',task:detailValue.task.name,kind:'assessment'})}>转交任务</Button>
        <Button onClick={back}>返回消息</Button></>:
      view==='records'?<><Button type="primary" disabled={!process} onClick={()=>process&&open(process)}>回到详情</Button><Button onClick={back}>返回收件箱</Button></>:
      view==='failures'?<><Button type="primary" disabled={!currentAttempt} onClick={()=>currentAttempt&&move('channel',{attempt:currentAttempt.name})}>核验回执</Button>
        <Button disabled={!currentAttempt?.can_retry} onClick={()=>currentAttempt&&move('channel',{attempt:currentAttempt.name})}>补发确认</Button>
        <Button disabled={!options.manage_channels} onClick={()=>nav.go('/desk/rehab-alerts/delivery')}>处理账号</Button>
        <Button onClick={back}>返回收件箱</Button></>:
      view==='channel'?<><Button type="primary" disabled={!channel?.can_retry||!confirmed||!reason.trim()||!!writer.pending||!!sent}
        loading={writer.busy} onClick={retry}>确认补发</Button>
        {sent&&<Button onClick={()=>move('result')}>查看原补发结果</Button>}
        <Button onClick={()=>move('failures')}>返回失败队列</Button></>:
      view==='result'?<><Button type="primary" onClick={()=>move('records',{tab:'all'})}>处理记录</Button><Button onClick={()=>move('failures')}>返回失败队列</Button></>:undefined}>
    {write}
    {view==='inbox'&&<Load {...rows} retry={rows.reload}>
      <Cards items={[
        {title:'本人未读',value:all.filter(r=>!r.read_at).length,note:'仅本人收件范围',onClick:()=>move('inbox',{tab:'unread'})},
        {title:'业务未完成',value:all.filter(r=>!blocked.includes(businessState(r))).length,note:'消息已读不会关闭任务',onClick:()=>move('inbox',{tab:'open'})},
        {title:'授权渠道投递异常',value:all.reduce((count,r)=>count+Number(r.attempts.some((a:Row)=>['Failed','Unknown','Suppressed'].includes(a.status))),0),note:'发送与送达分别记录'},
      ]}/>
      <Tabs activeKey={tab} onChange={v=>move('inbox',{tab:v,msg:''})} items={[
        {key:'all',label:'全部消息'},{key:'unread',label:'未读'},{key:'open',label:'业务未完成'},{key:'read',label:'已读消息'},
      ]}/>
      <div className="v15-toolbar">
        <Input.Search aria-label="查询消息" placeholder="消息内容 / 患者号 / 任务编号" value={input} allowClear onChange={e=>setInput(e.target.value)} onSearch={v=>nav.set({search:v,msg:''})}/>
        <Select aria-label="消息类型" allowClear value={type||undefined} options={opt(Array.from(new Set(all.map(r=>r.type))))} placeholder="全部消息类型" onChange={v=>nav.set({type:v,msg:''})}/>
        <Input aria-label="消息日期" type="date" max={options.now.slice(0,10)} value={day} onChange={e=>nav.set({day:e.target.value,msg:''})}/>
        <Button onClick={()=>nav.set({search:'',type:'',day:'',tab:'',msg:''})}>重置</Button><Button onClick={rows.reload}>刷新</Button>
      </div>
      <Panel title="本人业务消息" extra={<Typography.Text type="secondary">已选 {checked.length} 条</Typography.Text>}>
        <Grid rows={displayed} columns={messageCols} check={setChecked} checked={checked} chosen={current?.name} choose={r=>nav.set({msg:r.name},true)} size={20} onOpen={open}/>
        <small>已读仅记录阅读，不代替原业务办理、医师确认或签署。</small></Panel>
    </Load>}
    {['detail','trace'].includes(view)&&<Load {...detail} retry={detail.reload}>
      {detailValue?<><Ribbon row={detailValue.task}/>
        <Alert showIcon type="info" title="阅读、送达和临床任务办理分别留痕。请在原业务中核对当前状态。"/>
        {view==='detail'?<>
          <div className="v15-split"><Panel title="消息正文" extra={<Button type="link" onClick={()=>move('trace')}>提醒触达与原任务状态</Button>}>
            <Typography.Title level={5}>{detailValue.subject}</Typography.Title>
            <Facts values={ [['消息编号',detailValue.name],['业务事件',detailValue.event],['原任务',detailValue.source],['到达时间',shortDate(detailValue.at)]] }/>
          </Panel><Panel title="接收与当前责任"><Facts values={[
            ['接收人',detailValue.recipient],['原截止时间',shortDate(detailValue.task?.due)],['当前责任',detailValue.task?.actor_name],['业务状态',<State value={businessState(detailValue)}/>],
            ['阅读状态',<State value={detailValue.read_at?'Read':'Unread'}/>],['投递状态',<State value={detailValue.delivery}/>],
          ]}/>
          {!detailValue.read_at&&!nav.q.get('sender')&&<Button loading={writer.busy} disabled={!!writer.pending} onClick={()=>sendRead([detailValue.name])}>标记已读</Button>}
          </Panel></div>
          <Panel title="评估提醒详情与渠道回执"><Grid rows={detailValue.attempts} columns={attemptCols}/></Panel>
        </>:<div className="v15-split"><Panel title="触达与业务轨迹">
          <Timeline items={[
            ...detailValue.attempts.map((r:Row)=>({children:<>{shortDate(r.at)}　{r.channel}　<State value={r.status}/></>})),
            {children:detailValue.read_at?shortDate(detailValue.read_at)+'　本人已读':'本人尚未标记已读'},
            {children:<>原业务当前状态 <State value={businessState(detailValue)}/></>},
          ]}/>
        </Panel><Panel title="当前对象与办理条件"><Facts values={ [['原任务',detailValue.source],['患者',patient(detailValue)],['原截止',shortDate(detailValue.task?.due)],['办理入口','按原业务授权']] }/>
          <Button type="link" onClick={()=>move('detail')}>返回提醒详情</Button></Panel></div>}
      </>:<Empty description="请从收件箱选择一条消息"/>}
    </Load>}
    {view==='batch'&&<><Panel title={`本次选中的 ${selectedBatch.length} 条消息`}><Grid rows={selectedBatch} columns={messageCols}/></Panel>
      <Drawer open title="批量阅读确认" width="min(740px, 100vw)" onClose={back}
        footer={<div className="v15-drawer-actions"><Button type="primary" disabled={!selectedBatch.length||!confirmed||!!writer.pending} loading={writer.busy}
          onClick={()=>sendRead(selectedBatch.map(r=>r.name))}>标记已读</Button><Button onClick={back}>取消</Button></div>}>
        {write}<Facts values={ [['处理范围','本人收件箱'],['选中数量',selectedBatch.length],['本次变更','未读 → 已读'],['业务状态','由原业务维护']] }/>
        <Checkbox checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}>已核对本次阅读处理范围</Checkbox>
        <Panel title="选中消息"><Grid rows={selectedBatch} columns={[
          ['消息 / 事件','event',r=><>{r.name}<br/>{r.event}</>],['当前阅读','read_at',r=><State value={r.read_at?'Read':'Unread'}/>],
          ['原任务','source'],['业务状态','status',r=><State value={businessState(r)}/>],
        ]}/></Panel><Alert showIcon type="info" title="已读及授权变化的记录逐项反馈，原临床任务状态保持独立。"/>
      </Drawer>
    </>}
    {view==='records'&&<Load {...rows} retry={rows.reload}>
      <Tabs activeKey={tab==='issues'?'issues':'all'} onChange={v=>move('records',{tab:v})} items={[{key:'all',label:'处理记录'},{key:'issues',label:'投递异常记录'}]}/>
      {!!batchResult?.length&&<Panel title="本次批量阅读处理结果"><Grid rows={batchResult} columns={[
        ['消息','name'],['结果','status',r=><State value={r.status}/>],['说明','reason'],
      ]}/></Panel>}
      <Panel title="消息与业务处理记录" extra={<small>同一业务事件归并</small>}>
        <Grid rows={tab==='issues'?byEvent.filter(r=>r.attempts.some((a:Row)=>['Failed','Unknown','Suppressed'].includes(a.status))):byEvent}
          chosen={process?.name} choose={r=>nav.set({msg:r.name},true)} columns={[
            ['事件编号','event'],['主题','subject'],['阅读时间','read_at',r=>shortDate(r.read_at)],
            ['原任务','source'],['业务状态','status',r=><State value={businessState(r)}/>],['渠道','delivery',r=><State value={r.delivery}/>],
          ]}/>
      </Panel>
      {process&&<Panel title="所选事件与批量办理结果"><Facts values={[
        ['选中事件',process.event],['唯一原任务',process.source],['渠道尝试数量',process.attempts.length],['原业务状态',<State value={businessState(process)}/>],
      ]}/><Grid rows={process.attempts} columns={attemptCols}/></Panel>}
    </Load>}
    {isOps&&!options.message_ops&&<Alert showIcon type="warning" title="当前账号未获得消息运维授权。"/>}
    {view==='failures'&&options.message_ops&&<>
      <Alert showIcon type="warning" title="结果未知时先查询原渠道。只有明确失败且接收授权仍有效，才能补发。"/>
      <Steps size="small" current={0} items={['核验渠道回执','核对接收授权','确认补发范围','查看送达结果'].map(title=>({title}))}/>
      {failureToolbar}
      <Load {...failure} retry={failure.reload}><Panel title="授权范围内的推送异常" extra={<small>仅显示必要回执标识</small>}>
        <Grid rows={failure.data} chosen={currentAttempt?.name} choose={r=>nav.set({attempt:r.name},true)} columns={[
          ['消息 / 事件','event'],['渠道','channel'],['对象','recipient'],['回执状态','status',r=><State value={r.status}/>],['原业务','source'],
          ['操作','open',r=><Button type="link" onClick={()=>move('channel',{attempt:r.name})}>核验回执</Button>],
        ]}/></Panel>
        {currentAttempt&&<Panel title="当前消息补发前核查"><Facts values={[
          ['原尝试编号',currentAttempt.name],['原回执',<State value={currentAttempt.status}/>],
          ['绑定',currentAttempt.binding_ok?'有效':'失效或待核验'],['本次补发',currentAttempt.retry?.length?'已登记':'尚无补发'],
        ]}/></Panel>}</Load>
    </>}
    {['channel','result'].includes(view)&&options.message_ops&&<Load {...attempt} retry={attempt.reload}>
      {channel?<><Alert showIcon type={view==='result'&&sent?'success':'warning'} title={view==='result'&&sent?'补发核验与送达结果':
        '沿用原事件与原业务记录；原失败回执保留。渠道结果未知时不能重发。'}/>
        <div className="v15-split"><Panel title={view==='result'?'补发核验与回执':'投递与去重证据'}>
          <Grid rows={[channel,...(channel.retry||[])]} columns={attemptCols}/>
        </Panel><Panel title="补发对象与本次确认"><Facts values={[
          ['业务事件',channel.event],['原任务',channel.source],['接收对象',channel.recipient],['原渠道',channel.channel],
          ['原渠道结果',<State value={channel.status}/>],['绑定',channel.binding_ok?'有效':'失效 / 不可用'],
          ['院内补发',sent?<State value={sent.status}/>:undefined],
        ]}/>
        {view==='channel'&&!sent&&<><ProForm submitter={false}><ProFormTextArea label="补发原因" required
          fieldProps={{value:reason,onChange:e=>setReason(e.target.value),maxLength:1000}}/></ProForm>
          <Checkbox checked={confirmed} disabled={!channel.can_retry} onChange={e=>setConfirmed(e.target.checked)}>已核对接收人、原回执及当前授权</Checkbox></>}
        </Panel></div></>:<Empty description="请先选择原渠道尝试"/>}
    </Load>}
  </Frame>;
}
