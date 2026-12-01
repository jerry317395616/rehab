"""Independently labelled comparison of frozen, real screening samples."""
from rehab.function_access import business_whitelist
from contextlib import contextmanager
import csv
import io
import json
import frappe
from frappe.utils import now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.knowledge_permissions import reviewer,staff
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.scheduling_writes import controlled_write
from rehab.screening_api import atomic,can_screen,read,active,inspect
from rehab.screening_rules import RULE,canonical,text
from rehab.screening_sources import facts,allowed
from rehab.screening_validation_rules import admissions,labels,summarize,batch_names,aggregate
from rehab.rehab.doctype.rehab_screening_validation.rehab_screening_validation import operation

DOCTYPE='Rehab Screening Validation'

@contextmanager
def as_user(user):
    previous=frappe.session.user
    try:frappe.set_user(user);yield
    finally:frappe.set_user(previous)

def deny():frappe.throw('没有该筛查验证及其全部原始临床来源的当前权限。',frappe.PermissionError)

def save(doc,action):
    with operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def snapshot(doc):
    try:
        value=json.loads(doc.snapshot_json)
        if canonical(value)!=doc.snapshot_json or digest(value)!=doc.snapshot_digest or (value['company'],value['rule'])!=(doc.company,doc.rule):raise ValueError()
        if not isinstance(value['samples'],list) or not value['samples']:raise ValueError()
        return value
    except (TypeError,ValueError,KeyError):frappe.throw('验证资料摘要或来源不一致，请联系管理员。')

def access_sources(doc,user):
    """Recheck original patient, encounter, rule, field and old vital access."""
    if not staff(user) or user not in (doc.actor,doc.reviewer):deny()
    data=snapshot(doc)
    with as_user(user):
        rule=read(RULE,doc.rule)
        if rule.company!=doc.company or rule.content_digest!=data['rule_digest'] or not _visible_link('Company',doc.company,user):deny()
        content=json.loads(rule.content_json)
        if not allowed(content,user):deny()
        stale=[]
        for item in data['samples']:
            current=facts(item['admission'],content);original=item['source']
            if (current['admission'],current['patient'],current['company'],current['department'])!=(original['admission'],original['patient'],original['company'],original['department']):deny()
            if digest(original)!=item['source_digest']:frappe.throw('冻结样本来源摘要不一致。')
            vital=original.get('vital')
            if vital:
                if not _visible_link('Vital Signs',vital['name'],user):deny()
                old=frappe.get_doc('Vital Signs',vital['name'])
                if (old.patient,old.company,old.inpatient_record)!=(original['patient'],original['company'],original['admission']):deny()
            if digest(current)!=item['source_digest']:stale.append(item['admission'])
        return data,rule,stale

def visible_result(doc):
    data,rule,stale=access_sources(doc,frappe.session.user)
    pending=doc.status=='Pending'
    samples=[]
    for item in data['samples']:
        row={'admission':item['admission'],'source':item['source'],'observed_at':item['observed_at'],'source_changed':item['admission'] in stale}
        # The reference assessor does not see predictions until submitting.
        if doc.status=='Reviewed':row['match']=item['match']
        samples.append(row)
    return dict(name=doc.name,company=doc.company,rule=doc.rule,actor=doc.actor,reviewer=doc.reviewer,status=doc.status,
        sample_method=doc.sample_method,created_at=str(doc.creation),modified=str(doc.modified),reviewed_at=str(doc.reviewed_at or ''),
        rule_active=active(rule),source_changed=bool(stale),samples=samples,
        can_review=pending and doc.reviewer==frappe.session.user and reviewer() and not stale and active(rule),
        can_withdraw=pending and frappe.session.user in (doc.actor,doc.reviewer),
        labels=json.loads(doc.labels_json) if doc.status=='Reviewed' else None,
        summary=json.loads(doc.result_json) if doc.status=='Reviewed' else None,
        note='人工选择的在院样本，仅反映本批样本与独立参考判断的对照；不代表全院效果、真实诊断或临床授权。')

@business_whitelist(methods=['POST'])
def get_reviewers(company):
    if not can_screen() or not _visible_link('Company',company):deny()
    rows=frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},fields=['name','full_name'],limit_page_length=5001)
    if len(rows)>5000:frappe.throw('人员数量超过完整核对范围，请联系管理员。')
    return {'reviewers':[row for row in rows if row.name!=frappe.session.user and reviewer(row.name) and _visible_link('Company',company,row.name)]}

@business_whitelist(methods=['POST'])
def get_validation(name):
    if not staff():deny()
    name=checked(text,name,'验证编号')
    if not frappe.db.exists(DOCTYPE,name):deny()
    return visible_result(frappe.get_doc(DOCTYPE,name))

@business_whitelist(methods=['POST'])
def get_validations(company,page=1):
    if not staff() or not _visible_link('Company',company):deny()
    try:page=int(page)
    except (ValueError,TypeError):frappe.throw('页码无效。')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    rows=frappe.get_all(DOCTYPE,filters={'company':company},or_filters={'actor':frappe.session.user,'reviewer':frappe.session.user},fields=['name'],order_by='creation desc,name desc',limit_start=(page-1)*20,limit_page_length=21)
    result=[]
    for row in rows[:20]:
        doc=frappe.get_doc(DOCTYPE,row.name)
        try:
            data,rule,stale=access_sources(doc,frappe.session.user)
            result.append(dict(name=doc.name,rule=doc.rule,status=doc.status,actor=doc.actor,reviewer=doc.reviewer,creation=str(doc.creation),samples=len(data['samples']),source_changed=bool(stale)))
        except frappe.PermissionError:continue
    return dict(validations=result,page=page,has_more=len(rows)>20)


def aggregate_inputs(names,user):
    entries=[];batches=[];versions=[]
    for name in names:
        if not frappe.db.exists(DOCTYPE,name):deny()
        doc=frappe.get_doc(DOCTYPE,name)
        data,rule,stale=access_sources(doc,user)
        if doc.status!='Reviewed':frappe.throw('只能汇总已完成独立审核的验证批次。')
        try:
            refs=json.loads(doc.labels_json);summary=json.loads(doc.result_json)
        except (TypeError,ValueError):frappe.throw('验证批次参考判断或结果不完整。')
        entries.append(dict(name=doc.name,company=doc.company,rule=doc.rule,rule_digest=data['rule_digest'],samples=data['samples'],labels=refs,summary=summary))
        batches.append(dict(name=doc.name,company=doc.company,rule=doc.rule,actor=doc.actor,reviewer=doc.reviewer,
            sample_method=doc.sample_method,created_at=str(doc.creation),reviewed_at=str(doc.reviewed_at or ''),
            source_changed=bool(stale),rule_active=active(rule),summary=summary))
        versions.append((doc.name,str(doc.modified),doc.snapshot_digest,doc.labels_json,doc.result_json))
    result=checked(aggregate,entries)
    return dict(company=batches[0]['company'],rule=batches[0]['rule'],summary=result,batches=batches),versions


def aggregate_csv(result,at):
    """Export only reviewed batch metadata and recalculated counts, not patients."""
    fields=('sample_size','compared','true_positive','false_positive','false_negative','true_negative','screening_unknown','reference_uncertain','excluded_from_comparison','sensitivity','specificity','positive_predictive_value')
    output=io.StringIO(newline='');writer=csv.writer(output)
    writer.writerow(['范围','机构','规则版本','验证批次','抽样人','审核人','抽样时间','审核时间','样本选择方法','当前来源已变化',*fields])
    def safe(value):
        value='' if value is None else str(value)
        return "'"+value if value.startswith(('\t','\r','\n')) or value.lstrip().startswith(('=','+','-','@')) else value
    for row in result['batches']:
        writer.writerow([safe(x) for x in ['批次',row['company'],row['rule'],row['name'],row['actor'],row['reviewer'],row['created_at'],row['reviewed_at'],row['sample_method'],'是' if row['source_changed'] else '否',*[row['summary'].get(k) for k in fields]]])
    writer.writerow([safe(x) for x in ['合计',result['company'],result['rule'],'','','',str(at),'','','',*[result['summary'].get(k) for k in fields]]])
    return '\ufeff'+output.getvalue()


@business_whitelist(methods=['POST'])
def aggregate_validations(names):
    if not staff():deny()
    names=checked(batch_names,names);user=frappe.session.user
    result,versions=aggregate_inputs(names,user)
    # A separate current connection rechecks all participants and source fields
    # before returning combined evidence; no caller transaction is committed.
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        current,current_versions=aggregate_inputs(names,user)
        if current_versions!=versions:frappe.throw('验证批次已变化，请重新选择。')
    at=now_datetime();current.update(as_of=str(at),content=aggregate_csv(current,at),
        filename='筛查样本汇总-'+str(at.date())+'.csv',
        note='仅统计所选且当前有权访问的已审核样本；不证明随机抽样、全院代表性、真实诊断或临床效果。来源变更标志不改写历史判断。')
    return current

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def create_validation(company,rule,selected,assigned_reviewer,sample_method,request_id):
    if not can_screen():deny()
    actor_lock();company=checked(text,company,'机构');rule=checked(text,rule,'规则');selected=checked(admissions,selected)
    assigned_reviewer=checked(text,assigned_reviewer,'审核人');sample_method=checked(text,sample_method,'抽样说明',1000)
    if assigned_reviewer==frappe.session.user or not reviewer(assigned_reviewer):frappe.throw('须指定不同于抽样人的临床审核人。')
    key=request_key('screening-validation',request_id);request_digest=digest([company,rule,selected,assigned_reviewer,sample_method])
    existing=frappe.db.get_value(DOCTYPE,{'request_key':key},['name','request_digest'],as_dict=True)
    if existing:
        if existing.request_digest!=request_digest:frappe.throw('同一请求编号不能更换抽样内容。')
        return visible_result(frappe.get_doc(DOCTYPE,existing.name))
    source_rule=read(RULE,rule)
    if source_rule.company!=company or not active(source_rule):frappe.throw('须选择本机构当前已发布且未过期的规则。')
    samples=[]
    for admission in selected:
        at=now_datetime();result=inspect(admission,source_rule,at)
        if not result['source']['current']:frappe.throw('样本须为当前关联的实际在院记录。')
        samples.append(dict(admission=admission,observed_at=str(at),source=result['source'],source_digest=result['source_digest'],match=result['match']))
    data=dict(schema='rehab-screening-validation-v1',company=company,rule=rule,rule_digest=source_rule.content_digest,samples=samples)
    doc=frappe.get_doc(dict(doctype=DOCTYPE,company=company,rule=rule,actor=frappe.session.user,reviewer=assigned_reviewer,status='Pending',sample_method=sample_method,snapshot_json=canonical(data),snapshot_digest=digest(data),request_key=key,request_digest=request_digest))
    # Both participants must be able to read every selected frozen source.
    _,_,stale=access_sources(doc,assigned_reviewer)
    if stale:frappe.throw('抽样期间临床来源已变化，请重新选择。')
    save(doc,'create');return visible_result(doc)

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def review_validation(name,expected_modified,reference_labels,confirmed=False):
    from rehab.knowledge_rules import confirmation
    actor_lock();doc=frappe.get_doc(DOCTYPE,checked(text,name,'验证编号'),for_update=True);version(doc,expected_modified)
    if doc.status!='Pending' or doc.reviewer!=frappe.session.user or not reviewer():deny()
    if not checked(confirmation,confirmed,'独立临床确认'):frappe.throw('须确认独立依据已核对。')
    data,rule,stale=access_sources(doc,frappe.session.user)
    if stale or not active(rule):frappe.throw('规则已失效或部分来源发生变化，请重新抽样。')
    if isinstance(reference_labels,str):
        try:reference_labels=json.loads(reference_labels)
        except (TypeError,ValueError):frappe.throw('参考判断格式无效。')
    prepared=checked(labels,reference_labels,[s['admission'] for s in data['samples']]);result=checked(summarize,data['samples'],prepared)
    doc.update(dict(status='Reviewed',labels_json=canonical(prepared),result_json=canonical(result),reviewed_at=now_datetime()))
    save(doc,'review');return visible_result(doc)

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def withdraw_validation(name,expected_modified,reason):
    actor_lock();doc=frappe.get_doc(DOCTYPE,checked(text,name,'验证编号'),for_update=True);version(doc,expected_modified)
    if doc.status!='Pending' or frappe.session.user not in (doc.actor,doc.reviewer):deny()
    access_sources(doc,frappe.session.user);reason=checked(text,reason,'撤回原因',1000)
    doc.update(dict(status='Withdrawn',withdrawn_by=frappe.session.user,withdrawn_at=now_datetime(),withdraw_reason=reason))
    save(doc,'withdraw');return visible_result(doc)
