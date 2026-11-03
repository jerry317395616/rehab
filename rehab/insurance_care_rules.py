"""Project an explicit clinical intent without inventing a native treatment row."""
import copy
from datetime import datetime
from decimal import Decimal
from rehab.insurance_history_rules import clinical_sources,num
from rehab.insurance_rules import exact_arithmetic

CLINICAL_FIELDS=('name','patient','company','treatment_task','nursing_task','therapy_type','kind','status','docstatus','recorded_by','actual_start','actual_end','content_digest')


@exact_arithmetic
def project_clinical(history,records,proposal):
    h=copy.deepcopy(history);raw=copy.deepcopy(records);tasks={r['name']:r for r in raw['tasks']};orders={r['name']:r for r in raw['orders']};therapy={r['name']:r for r in raw['therapies']}
    d=proposal;t=tasks.get(d.get('treatment_task'));o=orders.get(d.get('rehab_order'))
    if not t or not o or (d.get('patient'),d.get('company'),d.get('therapy_type'),d.get('rehab_order'))!=(h['patient'],h['company'],t.get('therapy_type'),t.get('rehab_order')) or (o.get('patient'),o.get('company'),o.get('therapy_type'))!=(h['patient'],h['company'],t.get('therapy_type')):raise ValueError('专项或护理的实际任务、医嘱、患者及机构不一致。')
    if d.get('kind') not in ('TCM','Nursing') or not d.get('recorded_by'):raise ValueError('须明确本次临床种类及实际填写人。')
    competing=[r for r in raw['clinical_records'] if r['name']!=d['name'] and r.get('kind')==d['kind'] and r.get('status') in ('Draft','Submitted') and (r.get('treatment_task')==t['name'] if d['kind']=='TCM' else r.get('nursing_task')==d.get('nursing_task'))]
    if competing:raise ValueError('同一专项或护理执行对象存在其他有效记录，须核对原始唯一来源。')
    if not d.get('actual_start') or not d.get('actual_end'):raise ValueError('启用实时医保校验后，保存实际专项或护理内容须有完整实际起止；空白草稿不代表执行授权。')
    start=datetime.fromisoformat(str(d['actual_start']));end=datetime.fromisoformat(str(d['actual_end']))
    if start.tzinfo or end.tzinfo or not start<end<=datetime.fromisoformat(h['as_of']):raise ValueError('实际执行须使用完整医院本地时间且已经结束。')
    executions=[r for r in raw.get('executions',[]) if r.get('treatment_task')==t['name']]
    if executions:
        if len(executions)!=1 or executions[0]['status']!='Ended':raise ValueError('本次临床执行须对应唯一已正常结束的现场执行；中断和进行中事实须先复核。')
        a,b=datetime.fromisoformat(executions[0]['actual_start']),datetime.fromisoformat(executions[0]['actual_end'])
        if not ((start,end)==(a,b) if d['kind']=='TCM' else a<=start<end<=b):raise ValueError('临床实际时段须与原现场执行一致，护理须位于该实际时段内。')
    elif not datetime.fromisoformat(t['starts_at'])<=start<end<=datetime.fromisoformat(t['ends_at']):raise ValueError('未采用现场执行流程的历史记录须位于原任务时段内。')
    if d['kind']=='Nursing':
        nursing=next((n for n in raw['nursing_tasks'] if n['name']==d.get('nursing_task')),None)
        if not nursing or (nursing.get('patient'),nursing.get('company'),nursing.get('treatment_task'),nursing.get('therapy_type'),nursing.get('assigned_to'))!=(h['patient'],h['company'],t['name'],t['therapy_type'],d['recorded_by']):raise ValueError('护理执行须明确对应当前人员的同患者同任务原派工。')
    actual=[s for s in h['services'] if s.get('task')==t['name']]
    if len(actual)>1:raise ValueError('同一任务存在多份原生实际治疗，不能选择其中一份放行专项或护理。')
    if actual:
        service=actual[0]
        a,b=datetime.fromisoformat(service['starts_at']),datetime.fromisoformat(service['ends_at'])
        if not ((start,end)==(a,b) if d['kind']=='TCM' else a<=start<end<=b):raise ValueError('本次专项或护理时段与唯一原生实际治疗不一致。')
    else:
        source=d
        if d['kind']=='Nursing':
            forms=[r for r in raw['clinical_records'] if r.get('treatment_task')==t['name'] and r.get('kind')=='TCM' and str(r.get('docstatus'))=='1' and r.get('status')=='Submitted']
            if len(forms)>1:raise ValueError('同任务有多份已归档专项记录，不能任意选择治疗时段。')
            if forms:
                source=forms[0];a,b=datetime.fromisoformat(source['actual_start']),datetime.fromisoformat(source['actual_end'])
                if not a<=start<end<=b:raise ValueError('护理时段须位于同任务已归档专项实际时段内。')
        a,b=datetime.fromisoformat(str(source['actual_start'])),datetime.fromisoformat(str(source['actual_end']));delta=b-a
        if a.tzinfo or b.tzinfo or delta.total_seconds()<=0:raise ValueError('专项原始实际时段不明确。')
        item=therapy.get(t['therapy_type'],{}).get('item')
        service=dict(id='clinical:'+source['name'],source_type='Rehab Clinical Record',source_name=source['name'],task=t['name'],rehab_order=o['name'],therapy_type=t['therapy_type'],item_code=item,care_setting=o['care_setting'],department=o['clinical_department'],inpatient_record=o.get('inpatient_record'),starts_at=str(a),ends_at=str(b),sessions='1',minutes=num(Decimal(delta.days*86400000000+delta.seconds*1000000+delta.microseconds)/60000000),practitioner=None,requester=o.get('requested_by'),reviewer=o.get('reviewed_by'),assigned_to=t.get('assigned_to'))
        h['services'].append(service)
    # This is the current intent, never a fabricated Therapy Session in the
    # sealed native evidence or a second past visit. Later native treatment
    # reconciliation must still pair the real archived form exactly once.
    h['plans']=[p for p in h['plans'] if p['source_name']!=t['name']]
    current={k:d.get(k) for k in CLINICAL_FIELDS};raw['clinical_records']=[r for r in raw['clinical_records'] if r['name']!=d['name']]+[current]
    from rehab.insurance_execution_rules import reconcile
    h=reconcile(h,raw,current_intent=service['id'])
    h=clinical_sources(h,raw,current_intent=d['name'])
    return h,raw,service
