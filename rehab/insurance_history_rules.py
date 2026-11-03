"""Separate performed services, plans and immutable financial postings.

This is source reconciliation, not an insurance policy decision or clinical permit.
"""
from collections import defaultdict
from datetime import datetime,timedelta
from decimal import Decimal
import re
from rehab.insurance_rules import day,decimal,exact_arithmetic
from rehab.insurance_ledger_rules import signed

SCHEMA='rehab-insurance-history-v1'
SNAPSHOT='Rehab Insurance History'
MAX_ROWS=10000
KINDS={'task':'Rehab Treatment Task','session':'Therapy Session','invoice':'Sales Invoice'}


def source_kind(k):
    if not isinstance(k,str) or k not in KINDS:raise ValueError('请选择实际治疗任务、原生治疗或原生发票来源。')
    return k


def num(v):
    if not v:return '0'
    s=format(v,'f');return s.rstrip('0').rstrip('.') if '.' in s else s


def state(v):
    if str(v) not in ('0','1','2'):raise ValueError('原生单据状态不明确。')
    return str(v)


def moment(date_value,time_value):
    date_value=str(day(str(date_value)));value=str(time_value or '')
    m=re.fullmatch(r'(\d{1,2}):(\d{2}):(\d{2})(\.\d{1,6})?',value)
    if not m:raise ValueError('原生治疗缺少明确的实际开始时间。')
    return datetime.fromisoformat(date_value+' '+m[1].zfill(2)+':'+m[2]+':'+m[3]+(m[4] or ''))


def index(rows):
    if not isinstance(rows,list) or len(rows)>MAX_ROWS:raise ValueError('原始来源超过完整在线核对上限，不能截取后采集。')
    d={r['name']:r for r in rows}
    if len(d)!=len(rows) or any(not k for k in d):raise ValueError('原始来源身份缺失或重复。')
    return d


def clinical_sources(history,records,current_intent=None):
    """A submitted specialty/nursing form cannot disappear as zero treatment.

    It corroborates the linked actual service, never adds another billed visit.
    An unpaired, cancelled or uncertain clinical form remains unresolved.
    """
    if 'clinical_records' not in records:return history
    forms=index(records['clinical_records']);tasks=index(records['tasks']);nursing=index(records.get('nursing_tasks',[]));issues=[];seen=defaultdict(list);seen_nursing=defaultdict(list)
    for row in forms.values():
        def issue(code,message):issues.append(dict(code=code,source_type='Rehab Clinical Record',source_name=row['name'],message=message))
        t=tasks.get(row.get('treatment_task'))
        if row.get('patient') not in history.get('patient_members',[history['patient']]) or row.get('company')!=history['company'] or not t or row.get('patient')!=t.get('patient') or row.get('therapy_type')!=t.get('therapy_type'):issue('clinical_record_context','专项或护理记录的实际患者、机构、任务或项目不一致。');continue
        if row['name']==current_intent:continue # Private, explicit current intent; never public historical evidence.
        if str(row.get('docstatus'))!='1' or row.get('status')!='Submitted':issue('uncertain_clinical_record','未提交或已取消的专项/护理记录不能证明服务未发生，须保留原始来源并完成正式核对。');continue
        if row.get('kind') not in ('TCM','Nursing') or not row.get('recorded_by') or not row.get('content_digest'):issue('clinical_record_identity','临床表单种类、真实记录人或提交摘要不完整。');continue
        if row['kind']=='Nursing':
            n=nursing.get(row.get('nursing_task'))
            if not n or (n['patient'],n['company'],n['treatment_task'],n['therapy_type'])!=(t['patient'],history['company'],t['name'],t['therapy_type']):issue('nursing_record_context','护理表单未对应同患者、同机构、同治疗任务及项目的原始护理任务。');continue
            seen_nursing[n['name']].append(row['name'])
        if row['kind']=='TCM':seen[t['name']].append(row['name'])
        matches=[s for s in history['services'] if s['task']==t['name']]
        try:
            a,b=datetime.fromisoformat(str(row.get('actual_start'))),datetime.fromisoformat(str(row.get('actual_end')))
            if a.tzinfo or b.tzinfo or b<=a:raise ValueError()
            linked=len(matches)==1 and (a==datetime.fromisoformat(matches[0]['starts_at']) and b==datetime.fromisoformat(matches[0]['ends_at']) if row['kind']=='TCM' else datetime.fromisoformat(matches[0]['starts_at'])<=a<b<=datetime.fromisoformat(matches[0]['ends_at']))
        except (ValueError,TypeError):linked=False
        if not linked:issue('clinical_record_without_actual_service','已提交的专项/护理记录尚无时段一致的唯一原生已提交治疗，不能把它当作未治疗或零历史。')
    for task,names in seen.items():
        if len(names)>1:issues.append(dict(code='duplicate_specialty_record',source_type='Rehab Treatment Task',source_name=task,message='同一任务有多份已提交专项记录，须核对原始执行身份。'))
    for task,names in seen_nursing.items():
        if len(names)>1:issues.append(dict(code='duplicate_nursing_record',source_type='Rehab Nursing Task',source_name=task,message='同一护理任务存在多份已提交执行表单，须核对唯一原始来源。'))
    for n in nursing.values():
        t=tasks.get(n.get('treatment_task'));valid=bool(t and t.get('patient') in history.get('patient_members',[history['patient']]) and (n.get('patient'),n.get('company'),n.get('therapy_type'))==(t['patient'],history['company'],t['therapy_type']) and n.get('status') in ('Assigned','Verified','Mismatch','Completed','Not Completed','Cancelled'))
        if not valid:issues.append(dict(code='nursing_task_context',source_type='Rehab Nursing Task',source_name=n['name'],message='原护理任务的患者、机构、项目或状态不明确。'))
        elif n['status']=='Completed' and (not n.get('completed_by') or not n.get('completed_at') or not any(r.get('nursing_task')==n['name'] and r.get('kind')=='Nursing' and r.get('docstatus')=='1' and r.get('status')=='Submitted' for r in forms.values())):issues.append(dict(code='nursing_completion_without_record',source_type='Rehab Nursing Task',source_name=n['name'],message='已完成护理缺少真实完成人、时间或已提交护理表单，不能按未发生处理。'))
    history['clinical_records']=list(forms.values());history['nursing_tasks']=list(nursing.values());history['counts']['clinical_records']=len(forms);history['issues']+=issues;history['counts']['issues']=len(history['issues']);history['source_complete']=not history['issues']
    if history['issues']:history['financial_totals']=None
    return history


@exact_arithmetic
def assemble(context,records):
    from rehab.patient_history_rules import assemble_history
    return assemble_history(context,records,_assemble_patient)


def _assemble_patient(context,records):
    groups={k:index(records[k]) for k in ('orders','tasks','sessions','invoices','items','therapies','admissions','departments')}
    patient,company=context['patient'],context['company'];clock=datetime.fromisoformat(context['as_of'])
    if clock.tzinfo:raise ValueError('采集时刻须为医院本地时间。')
    orders,tasks,sessions,headers,items,therapies,admissions=(groups[k] for k in ('orders','tasks','sessions','invoices','items','therapies','admissions'))
    issues=[];services=[];plans=[];charges=[];clinical_documents=[];submitted_by_task=defaultdict(list)
    def issue(code,dt,name,message):issues.append(dict(code=code,source_type=dt,source_name=name,message=message))
    def same(row,dt):
        if (row.get('patient'),row.get('company'))!=(patient,company):issue('context_mismatch',dt,row['name'],'原始患者或机构与本次来源范围不一致。');return False
        return True
    for r in orders.values():same(r,'Rehab Order')
    for r in tasks.values():
        same(r,'Rehab Treatment Task')
        if r.get('status') not in ('Scheduled','Accepted','Completed','Not Completed','Cancelled'):issue('unknown_task_state','Rehab Treatment Task',r['name'],'实际任务状态不受支持，不能静默按零排程或零治疗处理。')
    def clinical(row,dt):
        name=row.get('rehab_order');o=orders.get(name)
        if not o:issue('unbound_order',dt,row['name'],'没有唯一明确的原康复医嘱，不能推测历史就诊或科室。');return {}
        if (o['patient'],o['company'],o['therapy_type'])!=(patient,company,row.get('therapy_type')):issue('order_mismatch',dt,row['name'],'原医嘱的患者、机构或治疗项目矛盾。')
        if o.get('care_setting') not in ('Outpatient','Inpatient','Bedside') or not o.get('clinical_department'):issue('missing_context',dt,row['name'],'原始临床场景或科室不完整。')
        if o.get('clinical_department') not in groups['departments']:issue('missing_department',dt,row['name'],'原生临床科室来源缺失。')
        if dt=='Rehab Treatment Task' and row.get('department')!=o.get('clinical_department'):issue('department_mismatch',dt,row['name'],'任务与原医嘱的实际科室不一致。')
        ip=admissions.get(o.get('inpatient_record'))
        if o.get('care_setting') in ('Inpatient','Bedside'):
            if not ip or (ip['patient'],ip['company'])!=(patient,company):issue('admission_mismatch',dt,row['name'],'原住院或床旁来源没有同患者同机构的明确住院。')
        elif o.get('inpatient_record'):issue('admission_mismatch',dt,row['name'],'门诊来源携带了住院关联。')
        return o
    for r in sorted(sessions.values(),key=lambda x:x['name']):
        same(r,'Therapy Session');s=state(r['docstatus'])
        if s!='1':
            clinical_documents.append({k:r.get(k) for k in ('name','docstatus','rehab_order','rehab_treatment_task','therapy_type','start_date','start_time','duration')})
            issue('unsubmitted_clinical_source' if s=='0' else 'cancelled_clinical_source','Therapy Session',r['name'],'未提交或已取消的临床记录不能证明服务未发生，须保留来源并完成正式核对。')
            continue
        o=clinical(r,'Therapy Session');t=tasks.get(r.get('rehab_treatment_task'));therapy=therapies.get(r.get('therapy_type'))
        if not therapy:issue('missing_therapy','Therapy Session',r['name'],'原生治疗项目缺失。')
        if r.get('rehab_treatment_task'):
            if not t or any(t.get(k)!=r.get(k) for k in ('patient','company','therapy_type','rehab_order')):issue('task_mismatch','Therapy Session',r['name'],'实际治疗与所指任务的身份不一致。')
            submitted_by_task[r['rehab_treatment_task']].append(r['name'])
            if t and (t['status'] in ('Cancelled','Not Completed') or t.get('therapy_session') and t['therapy_session']!=r['name']):issue('task_state_mismatch','Therapy Session',r['name'],'实际已提交治疗与任务关闭状态或回指不一致。')
            if t and t.get('department')!=o.get('clinical_department'):issue('department_mismatch','Therapy Session',r['name'],'实际治疗任务与原医嘱科室不一致。')
        start=None;end=None;minutes=None
        try:
            from rehab.execution_history_rules import native_interval
            start,end=native_interval(r);minutes=Decimal(str(r['duration']))
            if end>clock:raise ValueError('已提交治疗的实际结束时间晚于本次采集时刻。')
            ip=admissions.get(o.get('inpatient_record'))
            if ip and (not ip.get('admitted_datetime') or start<datetime.fromisoformat(ip['admitted_datetime']) or ip.get('discharge_datetime') and end>datetime.fromisoformat(ip['discharge_datetime'])):raise ValueError('实际治疗时间超出原生住院范围。')
        except (ValueError,TypeError,OverflowError,KeyError) as e:issue('actual_time_unknown','Therapy Session',r['name'],str(e))
        services.append(dict(id='session:'+r['name'],source_type='Therapy Session',source_name=r['name'],task=r.get('rehab_treatment_task'),rehab_order=r.get('rehab_order'),therapy_type=r.get('therapy_type'),item_code=therapy.get('item') if therapy else None,care_setting=o.get('care_setting'),department=o.get('clinical_department'),inpatient_record=o.get('inpatient_record'),starts_at=str(start) if start else None,ends_at=str(end) if end else None,sessions='1',minutes=num(minutes) if minutes is not None else None,practitioner=r.get('practitioner'),requester=o.get('requested_by'),reviewer=o.get('reviewed_by'),assigned_to=t.get('assigned_to') if t else None))
    for task,names in submitted_by_task.items():
        if len(names)>1:issue('duplicate_actual_task','Rehab Treatment Task',task,'同一实际任务有多份已提交治疗，保留全部原始来源，不能静默消重。')
    for r in sorted(tasks.values(),key=lambda x:x['name']):
        actual=submitted_by_task.get(r['name'],[])
        if r['status']=='Completed' and (len(actual)!=1 or r.get('therapy_session') not in actual):issue('missing_actual_execution','Rehab Treatment Task',r['name'],'已完成任务缺少唯一对应的原生已提交治疗。')
        if r['status'] not in ('Scheduled','Accepted') or actual:continue
        o=clinical(r,'Rehab Treatment Task');start=end=None;minutes=None
        try:
            start=datetime.fromisoformat(r['starts_at']);end=datetime.fromisoformat(r['ends_at'])
            if start.tzinfo or end.tzinfo or end<=start:raise ValueError('实际排程时段无效。')
            delta=end-start;minutes=Decimal(delta.days*86400000000+delta.seconds*1000000+delta.microseconds)/60000000
        except (ValueError,TypeError,KeyError) as e:issue('planned_time_unknown','Rehab Treatment Task',r['name'],str(e))
        therapy=therapies.get(r['therapy_type'])
        if not therapy:issue('missing_therapy','Rehab Treatment Task',r['name'],'原生排程项目缺失。')
        plans.append(dict(id='task:'+r['name'],source_type='Rehab Treatment Task',source_name=r['name'],rehab_order=r['rehab_order'],therapy_type=r['therapy_type'],item_code=therapy.get('item') if therapy else None,status=r['status'],care_setting=o.get('care_setting'),department=o.get('clinical_department'),starts_at=str(start) if start else None,ends_at=str(end) if end else None,sessions='1',minutes=num(minutes) if minutes is not None else None,assigned_to=r.get('assigned_to')))
    service_by_name={s['source_name']:s for s in services};originals={};returns=[];used=defaultdict(lambda:[Decimal(0)]*4);forwards=defaultdict(list)
    for r in sorted(items.values(),key=lambda x:x['name']):
        h=headers.get(r.get('parent'))
        if not h:issue('missing_invoice','Sales Invoice Item',r['name'],'原始发票缺失。');continue
        same(h,'Sales Invoice');s=state(h['docstatus'])
        if str(r['docstatus'])!=s or (r.get('parenttype'),r.get('parentfield'))!=('Sales Invoice','items'):issue('invoice_parent_mismatch','Sales Invoice Item',r['name'],'发票明细的父表归属或提交状态矛盾。')
        if not context.get('customer') or h.get('customer')!=context['customer']:issue('customer_mismatch','Sales Invoice',h['name'],'发票客户与当前原生患者客户不一致，不能猜测原归属。')
        is_return=str(h.get('is_return'))=='1';origin=items.get(r.get('sales_invoice_item'))
        session_name=r.get('reference_dn') if r.get('reference_dt')=='Therapy Session' else None
        if is_return and origin and origin.get('reference_dt')=='Therapy Session':
            if session_name and session_name!=origin['reference_dn']:issue('return_service_mismatch','Sales Invoice Item',r['name'],'退费改换了原收费实际治疗。')
            session_name=origin['reference_dn']
        actual=service_by_name.get(session_name)
        if not actual:issue('unbound_actual_charge','Sales Invoice Item',r['name'],'原始费用未明确对应本系统已提交的康复实际治疗，不能按项目名称、计划或当前映射推测其统计归属。')
        elif (r.get('rehab_order') and r['rehab_order']!=actual['rehab_order']) or r['item_code']!=actual['item_code']:issue('charge_project_mismatch','Sales Invoice Item',r['name'],'收费项目或医嘱与原实际治疗的当前原生映射不一致。')
        q=a=net=coverage=stock=None
        try:
            day(h['posting_date']);q=signed(r['qty']);a=signed(r['amount']);net=signed(r['net_amount']);coverage=signed(r['insurance_coverage_amount'] or '0');stock=signed(r['stock_qty']);factor=decimal(r['conversion_factor'],True)
            if not r.get('uom') or not r.get('stock_uom') or stock!=q*factor:raise ValueError('原生收费计量单位、换算或基本数量不一致。')
            if not h.get('currency'):raise ValueError('原发票币种缺失。')
            if abs(coverage)>abs(net):raise ValueError('原生医保承担金额超过原明细未税净额。')
            if is_return:
                if q>=0 or a>0 or net>0 or coverage>0 or not h.get('return_against') or not r.get('sales_invoice_item'):raise ValueError('退费须有负数数量及明确原发票、原明细。')
                returns.append((r,h,q,a,net,coverage))
            elif str(h.get('is_return'))=='0':
                if q<=0 or a<0 or net<0 or coverage<0 or h.get('return_against') or r.get('sales_invoice_item'):raise ValueError('正常收费数量、金额或原单标记无效。')
                originals[r['name']]=(r,h,q,a,net,coverage)
                if s=='1' and session_name:forwards[session_name].append(r['name'])
            else:raise ValueError('原单退费标志不明确。')
        except (ValueError,TypeError,KeyError) as e:issue('invalid_charge','Sales Invoice Item',r['name'],str(e))
        charges.append(dict(id='charge:'+r['name'],source_type='Sales Invoice Item',source_name=r['name'],invoice=h['name'],docstatus=s,direction='Credit' if is_return else 'Debit',original_invoice=h.get('return_against'),original_item=r.get('sales_invoice_item'),session=session_name,therapy_type=actual['therapy_type'] if actual else None,rehab_order=actual['rehab_order'] if actual else r.get('rehab_order'),service_at=actual['starts_at'] if actual else None,posting_date=h['posting_date'],posting_time_precision='Date',item_code=r['item_code'],currency=h.get('currency'),uom=r.get('uom'),stock_uom=r.get('stock_uom'),qty=num(q) if q is not None else None,stock_qty=num(stock) if stock is not None else None,amount=num(a) if a is not None else None,net_amount=num(net) if net is not None else None,insurance_coverage_amount=num(coverage) if coverage is not None else None,insurance_coverage=r.get('insurance_coverage'),insurance_payor=r.get('insurance_payor')))
    for r,h,q,a,net,coverage in returns:
        original=originals.get(r['sales_invoice_item']);valid=bool(original)
        if valid:
            line,parent,oq,oa,on,oc=original
            valid=parent['name']==h['return_against'] and (parent['docstatus']=='1' or h['docstatus']=='2' and parent['docstatus']=='2') and day(h['posting_date'])>=day(parent['posting_date']) and all(r.get(k)==line.get(k) for k in ('item_code','uom','stock_uom','conversion_factor','insurance_coverage','insurance_payor')) and h.get('currency')==parent.get('currency') and all(abs(v)<=v0 for v,v0 in zip((q,a,net,coverage),(oq,oa,on,oc)))
            if h['docstatus']=='1':
                values=used[line['name']]
                for i,v in enumerate((q,a,net,coverage)):values[i]-=v
                valid=valid and all(v<=v0 for v,v0 in zip(values,(oq,oa,on,oc)))
        if not valid:issue('invalid_return_graph','Sales Invoice Item',r['name'],'原退费引用、状态、日期、项目、币种或逐原明细累计退费上限不一致。')
    for name,lines in forwards.items():
        if len(lines)>1:issue('duplicate_forward_charge','Therapy Session',name,'同一实际治疗对应多笔有效正向收费，不能用退费抵消原始重复来源。')
    financial=defaultdict(lambda:[Decimal(0)]*6)
    for r in charges:
        if r['docstatus']!='1' or any(r[k] is None for k in ('qty','net_amount','insurance_coverage_amount')):continue
        values=financial[(r['therapy_type'] or '',r['item_code'],r['uom'],r['currency'])];q=signed(r['qty']);a=signed(r['net_amount']);coverage=signed(r['insurance_coverage_amount'])
        if r['direction']=='Debit':values[0]+=q;values[2]+=a
        else:values[1]-=q;values[3]-=a
        values[4]+=q;values[5]+=coverage
    totals=[dict(therapy_type=k[0] or None,item_code=k[1],uom=k[2],currency=k[3],submitted_charge_qty=num(v[0]),submitted_credit_qty=num(v[1]),submitted_charge_net_amount=num(v[2]),submitted_credit_net_amount=num(v[3]),submitted_net_qty=num(v[4]),submitted_net_amount=num(v[2]-v[3]),submitted_net_insurance_amount=num(v[5])) for k,v in sorted(financial.items(),key=lambda x:tuple(str(v or '') for v in x[0]))]
    result=dict(schema=SCHEMA,company=company,patient=patient,as_of=context['as_of'],time_zone=context.get('time_zone'),timezone_configured=bool(context.get('timezone_configured')),source_complete=not issues,scope='本系统同患者同机构的现有原生记录与现场执行事实；不包含未接入的HIS历史。',services=services,plans=plans,charges=charges,clinical_documents=clinical_documents,issues=issues,financial_totals=totals if not issues else None,counts=dict(actual_services=len(services),active_plans=len(plans),financial_rows=len(charges),draft_sessions=sum(str(r['docstatus'])=='0' for r in sessions.values()),cancelled_sessions=sum(str(r['docstatus'])=='2' for r in sessions.values()),issues=len(issues)),medical_policy_authorized=False,clinical_execution_authorized=False,insurance_rule_check_performed=False)
    from rehab.insurance_execution_rules import reconcile
    return reconcile(result,records)
