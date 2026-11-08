"""Department workbench: one server-side read window shared by all drilldowns."""
from collections import Counter, defaultdict
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, get_system_timezone, getdate, now_datetime

from rehab import workbench_v15_store as S, workbench_v15_tasks as T
from rehab.operations_v13_metrics import actual


def window(day, cutoff=None):
    day = S.day(day)
    now = now_datetime()
    if day > now.date():
        frappe.throw('统计日期不能晚于今天。')
    until = min(now, get_datetime(str(day+timedelta(days=1))) - timedelta(microseconds=1))
    if cutoff:
        try:
            value = get_datetime(cutoff)
            if value.tzinfo or value.date()!=day or value>until:
                raise ValueError
            until=value
        except (TypeError,ValueError):
            frappe.throw('统计时点不属于所选业务日。')
    return day, now, until


def patients(company, department, day, only_actor=None):
    from rehab.patient_center_api import patient_doc
    from rehab.patient_episode_api import read_episode
    from rehab.treatment_hold_rules import order_encounter

    day = getdate(day)

    if not S.in_scope(frappe.session.user,'Company',company) or not S.scope(company,department):
        S.deny()
    if not all(frappe.has_permission(dt,'read') for dt in ('Patient','Rehab Patient Episode','Rehab Order')):
        S.deny('当前岗位无法完整读取在治患者来源。')
    fields = ('patient','patient_name','care_setting','inpatient_record','patient_encounter',
              'assigned_therapist','requested_by','clinical_reviewer','therapy_type','start_date','end_date')
    filters = dict(company=company,clinical_department=department,status='Authorized',
                   start_date=['<=',str(day)],end_date=['>=',str(day)])
    active = S.visible_rows('Rehab Order',filters,fields) if frappe.has_permission('Rehab Order','read') else []
    result = {}
    def add(row):
        prior=result.get(row['patient'])
        priority=lambda r:(r['care']=='Inpatient',bool(r['episode']),r.get('activity_at') or '',r['encounter'])
        if prior and priority(prior)>priority(row):
            return
        result[row['patient']]=row

    episode_filters=dict(company=company,status='Active')
    # Only a responsible clinician, active team member or current assignee
    # can make an episode appear in a personal patient list.
    episode_ids = frappe.get_all('Rehab Patient Episode',filters=episode_filters,
                                 pluck='name',limit_page_length=3001)
    if len(episode_ids)>3000:
        frappe.throw('有效疗程来源超过在线范围。')
    for name in episode_ids:
        value=S.checked(read_episode,name)
        if not value:
            continue
        episode,person,visit=value
        if visit.get('department')!=department or (episode.starts_on and getdate(episode.starts_on)>day) or (
                episode.ends_on and getdate(episode.ends_on)<day) or getdate(episode.opened_at)>day:
            continue
        if only_actor and episode.responsible_physician!=only_actor:
            if not episode.responsible_team or not frappe.db.exists('Rehab Therapy Team Member', {
                'parent':episode.responsible_team,'therapist':only_actor,'valid_from':['<=',str(day)],'valid_to':['>=',str(day)]}):
                continue
        key=episode.encounter_key
        if key.startswith('ip:'):
            admission=frappe.db.get_value('Inpatient Record',key[3:],['status','docstatus','patient','company'],as_dict=True)
            if not admission or admission.docstatus==2 or admission.status not in ('Admitted','Discharge Scheduled') or (admission.patient,admission.company)!=(person.name,company) or frappe.db.get_value('Patient',person.name,'inpatient_record')!=key[3:]:continue
        if not key.startswith(('ip:','pe:')):
            continue
        add(dict(name=person.name,patient=person.name,patient_name=person.patient_name,
            encounter=key,episode=episode.name,care='Inpatient' if key.startswith('ip:') else 'Outpatient',
            location=T.location(episode,key),actor=episode.responsible_physician,actor_name=T.username(episode.responsible_physician),
            label=episode.title,company=company,department=department,activity_at=str(episode.opened_at)))
    for order in active:
        if only_actor and order.assigned_therapist != only_actor and order.requested_by != only_actor and order.clinical_reviewer != only_actor:
            continue
        doc = S.checked(T.T._order,order.name)
        if not doc:
            continue
        visit = order_encounter(doc)
        if not visit or visit == 'legacy':
            continue
        person = S.checked(patient_doc,order.patient)
        if not person:
            continue
        from rehab.discharge_status import visible_states
        state = visible_states({order.name:doc}).get(order.name)
        if state not in ('inpatient','outpatient'):
            continue
        episode = ''
        for name in frappe.get_all('Rehab Patient Episode Link',
                filters=dict(section='orders',source_name=order.name,company=company,patient=order.patient,status='Active'),
                pluck='episode',limit_page_length=21):
            e = S.checked(read_episode,name)
            if e and e[0].encounter_key==visit and e[0].status=='Active':
                episode=name
                break
        add(dict(name=order.patient,patient=order.patient,patient_name=order.patient_name,
            encounter=visit,episode=episode,care='Inpatient' if state=='inpatient' else 'Outpatient',
            location=T.location(doc,visit),actor=order.assigned_therapist,actor_name=T.username(order.assigned_therapist),
            label=order.therapy_type,company=company,department=department,activity_at=str(order.start_date)))
    return sorted(result.values(),key=lambda row:(row['patient_name'] or '',row['name']))


def handoffs(company, department, day, cutoff):
    from rehab.transfer_api import read
    begin = str(day)+' 00:00:00'
    native = frappe.db.sql('''select d.transfer_request as ref from `tabRehab Transfer Decision` d
        join `tabRehab Transfer Request` r on r.name=d.transfer_request
        join `tabRehab Treatment Task` t on t.name=r.source_task
        where d.decision='Accepted' and r.company=%s and t.department=%s
        and d.creation between %s and %s limit 3001''',(company,department,begin,cutoff),as_dict=True)
    if len(native)>3000:
        frappe.throw('交接数量超过在线范围。')
    counts = Counter()
    for row in native:
        value = S.checked(read,row.ref)
        if value:
            counts[value[0].receiver]+=1
    for row in S.rows('assessment_transfer',dict(company=company,department=department,state='Accepted',
            modified=['between',[begin,cutoff]]),limit=3001):
        if S.checked(T.source,'assessment',row.source):
            counts[row.principal]+=1
    return counts


def overview(company, department, day, cutoff=None, queue_projection=False, source_data=None):
    if not S.scope(company,department):
        S.deny()
    day, now, at = window(day,cutoff)
    common = dict(company=company,department=department,status=['!=','Cancelled'],creation=['<=',at])
    start = day-timedelta(days=6)
    task_range = [str(day)+' 00:00:00',str(day)+' 23:59:59.999999']
    missing = {}
    def read(label,fn,*args,**kwargs):
        value = S.checked(fn,*args,**kwargs)
        if value is None:
            missing[label]='该来源暂不可用或缺少当前权限；请核对范围后刷新。'
        return value

    active = read('在治患者',patients,company,department,day)
    assessments = read('评估',T.list_native,'assessment',dict(common,due_date=str(day)),queue_projection=queue_projection)
    treatments = read('治疗',T.list_native,'treatment',dict(common,starts_at=['between',task_range]),queue_projection=queue_projection)
    earlier = read('历史评估逾期',T.list_native,'assessment',dict(common,status=['in',sorted(T.LIVE)],due_date=['<',str(day)]),queue_projection=queue_projection)
    old_treatments = read('治疗逾期',T.list_native,'treatment',dict(common,status=['in',sorted(T.LIVE)],ends_at=['<',str(at)]),queue_projection=queue_projection)
    old_nursing = read('护理逾期',T.list_native,'nursing',dict(common,status=['in',sorted(T.LIVE)],due_at=['<',str(at)]),queue_projection=queue_projection)
    reviews = read('医嘱待确认',T.list_native,'review',dict(company=company,clinical_department=department,status=['in',['Pending Review','Awaiting Signature']],creation=['<=',at]),queue_projection=queue_projection)
    runs = read('实际执行',actual,company,department,str(start),str(day))
    if runs is not None:
        runs = [r for r in runs if get_datetime(r['end']) <= at]
    eval_rows = read('评估完成',S.visible_rows,T.ASSESSMENT,dict(company=company,department=department,
                     status='Completed',docstatus=1,submitted_at=['between',[str(start)+' 00:00:00',str(at)]]),
                     T.AF)
    submitted = []
    if eval_rows is not None:
        for row in eval_rows:
            if S.checked(T.source,'assessment',row.name):
                submitted.append(row)
    handed = read('交接',handoffs,company,department,day,at)
    todays_runs = [r for r in runs or [] if r['end'][:10]==str(day)]
    todays_eval = [r for r in submitted if str(r.submitted_at)[:10]==str(day)]
    ranks = defaultdict(lambda:dict(assessment=0,treatment=0,handoff=0))
    for row in todays_runs:
        ranks[row['actor']]['treatment']+=1
    for row in todays_eval:
        ranks[row.submitted_by]['assessment']+=1
    for who,count in (handed or {}).items():
        ranks[who]['handoff']+=count
    by_day_t = Counter(r['end'][:10] for r in runs or [])
    by_day_a = Counter(str(r.submitted_at)[:10] for r in submitted)
    trend = [dict(date=str(d), treatment=by_day_t[str(d)] if runs is not None else None,
                  assessment=by_day_a[str(d)] if eval_rows is not None else None,
                  partial=d==day and day==now.date())
             for i in range(7) for d in (start+timedelta(days=i),)]
    issues = [row for row in treatments or [] if row['issue']]
    overdue = list({(r['kind'],r['name']):r for r in [*(earlier or []),*(old_treatments or []),*(old_nursing or []),
        *(r for r in assessments or [] if r['status'] in T.LIVE and get_datetime(r['due'])<at)]}.values())
    summary_only = 'Rehab Workbench Summary' in S.roles() and not S.roles() & (S.DEPARTMENT-{'Rehab Workbench Summary'})
    can_export = bool(S.roles() & {'Rehab Manager','Rehab Report Operator'} and frappe.session.user!='Administrator')
    finished_due = ({r.name for r in submitted} if eval_rows is not None else set()) & {r['name'] for r in assessments or []}
    finished_slots = {r['task'] for r in runs or []} & {r['name'] for r in treatments or []}
    for row in [*(assessments or []),*(treatments or []),*overdue]:
        row['overdue'] = row['status'] in T.LIVE and get_datetime(row['due'])<at
    def identities(rows):
        return sorted((r['kind'],r['name'],r['version'],r['status'],r['actor'] or '',r['due'],S.json_text(r.get('issue'))) for r in rows or [])
    fingerprint = S.key(company,department,str(at), S.json_text([
        active,identities(assessments),identities(treatments),identities(overdue),identities(reviews),handed,trend,missing,
        [(r['name'],r['modified']) for r in runs or []],
        [(r.name,str(r.modified)) for r in submitted],
    ]))
    if source_data is not None:source_data.update(runs=runs,assessments=submitted)
    return dict(company=company,department=department,day=str(day),cutoff=str(at),refreshed=str(now),
        definition='V15-科室运行-2',basis='患者和待处理事项采用查询时仍有效的原业务状态；安排按当前保存的业务日期筛选；完成量按实际结束或提交时间归期，不构造过去状态快照。',
        timezone=get_system_timezone(),snapshot=fingerprint,unavailable=missing,
        can_detail=not summary_only,can_export=can_export,partial=day==now.date(),
        patients=[] if summary_only else active, assessments=[] if summary_only else assessments,
        treatments=[] if summary_only else treatments, issues=[] if summary_only else issues,
        overdue=[] if summary_only else overdue,reviews=[] if summary_only else reviews,
        workload=[] if summary_only else sorted(
            (dict(name=who,label=T.username(who),**counts) for who,counts in ranks.items()),
            key=lambda r:(-r['treatment'],-r['assessment'],r['name'])),
        trend=trend, totals=dict(
            patients=len(active) if active is not None else None,
            inpatient=sum(r['care']=='Inpatient' for r in active or []) if active is not None else None,
            outpatient=sum(r['care']=='Outpatient' for r in active or []) if active is not None else None,
            assessments=len(assessments) if assessments is not None else None,
            treatments=len(treatments) if treatments is not None else None,
            assessment_finished=len(todays_eval) if eval_rows is not None else None,
            treatment_finished=len(todays_runs) if runs is not None else None,
            assessment_due_finished=len(finished_due) if assessments is not None and eval_rows is not None else None,
            treatment_slots_finished=len(finished_slots) if treatments is not None and runs is not None else None,
            handoff=sum(handed.values()) if handed is not None else None,
            overdue=len(overdue) if all(v is not None for v in (assessments,earlier,old_treatments,old_nursing)) else None,
            review_pending=len(reviews) if reviews is not None else None,
            impacted=len(issues) if treatments is not None else None))
