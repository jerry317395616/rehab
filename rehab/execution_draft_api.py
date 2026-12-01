"""Original-actor-only, append-versioned end drafts and request preparation."""
from rehab.function_access import business_whitelist, business_functions
import frappe
from frappe.utils import now_datetime,get_datetime
from rehab.execution_rules import operation
from rehab.execution_draft_rules import DRAFT,content,bind,validate,submission_digest,template_result,bound_template
from rehab.execution_rules import end_values
from rehab.onsite_rules import canonical,digest
from rehab.protocol_api import checked,request_key
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write


def latest(run,lock=False):
    rows=frappe.db.sql('select name from `tab'+DRAFT+'` where execution=%s order by revision desc limit 1'+(' for update nowait' if lock else ''),(run.name,),as_dict=True)
    row=frappe.get_doc(DRAFT,rows[0].name,for_update=lock) if rows else None
    if row:checked(bind,row,run)
    return row


def public(row,run):
    if not row:return None
    raw=checked(bind,row,run)
    frozen=raw.pop('medical_template_snapshot',None)
    return dict(name=row.name,execution=run.name,status=row.status,form_kind=row.form_kind,revision=row.revision,recorded_at=row.recorded_at,
        based_on=row.based_on,content=raw,submission_id=row.submission_id if row.status in ('Prepared','Consumed') else None,
        **({'medical_template_snapshot':frozen} if frozen else {}),
        proposed_end=run.actual_end if row.status=='Consumed' else (row.recorded_at if raw['time_mode']=='Now' else raw['actual_end']) if row.status=='Prepared' else None)


def own(run,task):
    from rehab.execution_api import _own
    _own(task,run)


def version(current,expected):
    if (current.name if current else '')!=(expected or ''):frappe.throw('本人草稿已有其他版本，请先核对服务器草稿；本页输入不能覆盖其他窗口内容。',frappe.TimestampMismatchError)


def prior(key,signature,run):
    rows=frappe.db.sql('select name from `tab'+DRAFT+'` where request_key=%s limit 1 for update nowait',(key,),as_dict=True)
    if not rows:return None
    row=frappe.get_doc(DRAFT,rows[0].name,for_update=True);checked(bind,row,run)
    if row.request_digest!=signature:frappe.throw('原草稿请求不能改换内容或任务。')
    return row


def append(run,current,status,kind,raw,key,signature,submission_id=None):
    row=frappe.get_doc(dict(doctype=DRAFT,execution=run.name,treatment_task=run.treatment_task,patient=run.patient,company=run.company,rehab_order=run.rehab_order,
        episode=run.episode,encounter_key=run.encounter_key,actor=run.actor,context_digest=run.context_digest,based_on=str(run.modified),
        revision=(current.revision if current else 0)+1,status=status,form_kind=kind,content_json=canonical(raw),content_digest=digest(raw),recorded_at=now_datetime(),
        request_key=key,request_digest=signature,submission_id=submission_id))
    with operation('draft-event'):row.insert(ignore_permissions=True)
    return row


def scope(name):
    from rehab.execution_api import _read
    task,order,run=_read(name,True);own(run,task)
    return task,order,run,latest(run,True)


def receipt(row,current,run,recovered=False):
    return dict(draft=public(row,run),current_draft=public(current,run),is_current=bool(current and current.name==row.name),recovered=recovered,
        execution_status=run.status,treatment_completed=False,billing_created=False)


def resolved_template(task,run,name,current=None,lock=True):
    if not name:return None
    frozen=checked(bound_template,current,run) if current and current.status in ('Saved','Prepared') else None
    if frozen and frozen['template']==name:return frozen
    from rehab.medical_templates import snapshot
    return snapshot(name,run.company,task.department,run.patient,run.encounter_key,run.episode,lock=lock,kind='Treatment')


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def save_draft(name,expected_modified,form_kind,content_json,request_id,draft_revision=''):
    from rehab.execution_api import _version
    task,order,run,current=scope(name);raw=checked(content,content_json)
    if form_kind not in ('End','Interrupt'):frappe.throw('草稿登记方式无效。')
    key=request_key('execution-draft-save',request_id);signature=digest([run.name,form_kind,raw,str(expected_modified)])
    old=prior(key,signature,run)
    if old:return receipt(old,current,run,True)
    _version(run,expected_modified);version(current,draft_revision)
    if run.status!='Running':frappe.throw('实际执行已经结束，不能覆盖为新的待提交草稿。')
    if current and current.status=='Prepared':frappe.throw('已有待核对的提交请求，请先查询原结果或明确取消本次待提交版本。')
    frozen=resolved_template(task,run,raw.get('medical_template'),current)
    if frozen:raw['medical_template_snapshot']=frozen
    row=append(run,current,'Saved',form_kind,raw,key,signature)
    return receipt(row,row,run)


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def prepare_finish(name,expected_modified,form_kind,content_json,request_id,draft_revision=''):
    from rehab.execution_api import _version
    task,order,run,current=scope(name);raw=checked(content,content_json)
    if form_kind not in ('End','Interrupt'):frappe.throw('结束登记方式无效。')
    key=request_key('execution-draft-prepare',request_id);signature=digest([run.name,form_kind,raw,str(expected_modified)])
    old=prior(key,signature,run)
    if old:return receipt(old,current,run,True)
    _version(run,expected_modified);version(current,draft_revision)
    if run.status!='Running':frappe.throw('实际执行已结束或中断，请核对原保存结果。')
    if current and current.status=='Prepared':frappe.throw('原提交结果待核对，不能创建新的提交请求。')
    errors=checked(validate,raw,get_datetime(run.actual_start),now_datetime(),form_kind=='Interrupt')
    frozen=resolved_template(task,run,raw.get('medical_template'),current)
    try:template_result(raw['result'],frozen)
    except ValueError as error:errors.append(dict(field='result',message=str(error)))
    if errors:return dict(validation_errors=errors,draft=public(current,run),prepared=False,treatment_completed=False,billing_created=False)
    if frozen:raw['medical_template_snapshot']=frozen
    row=append(run,current,'Prepared',form_kind,raw,key,signature,request_id)
    return dict(**receipt(row,row,run),prepared=True)


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def discard_draft(name,expected_modified,draft_revision,request_id):
    from rehab.execution_api import _version
    task,order,run,current=scope(name);key=request_key('execution-draft-discard',request_id);signature=digest([run.name,draft_revision])
    old=prior(key,signature,run)
    if old:return receipt(old,current,run,True)
    _version(run,expected_modified);version(current,draft_revision)
    if not current or run.status!='Running':frappe.throw('当前草稿不能取消；请核对原执行是否已经保存结束。')
    raw=checked(bind,current,run);row=append(run,current,'Discarded',current.form_kind,raw,key,signature)
    return receipt(row,row,run)


def assert_prepared(run,revision,request_id,payload_digest):
    current=latest(run,True)
    if not current:
        if revision:frappe.throw('指定的原提交草稿不存在。')
        return None
    version(current,revision)
    if current.status!='Prepared' or current.submission_id!=request_id:frappe.throw('须先确认本人的待提交草稿及原请求标识。')
    raw=checked(bind,current,run);interrupted=current.form_kind=='Interrupt'
    amount,unit,result,reaction=checked(end_values,raw['amount'],raw['unit'],raw['result'],raw['reaction'],interrupted)
    expected=submission_digest(run.name,amount,unit,result,reaction,interrupted,raw['time_mode'],raw['actual_end'],raw['entry_reason'],raw.get('medical_template',''))
    if expected!=payload_digest:frappe.throw('本次提交内容与已确认的原草稿不一致，不能覆盖或另建执行。')
    return current


def consume(run,current,request_id):
    if not current:return
    raw=checked(bind,current,run)
    append(run,current,'Consumed',current.form_kind,raw,request_key('execution-draft-consume',request_id),digest([run.name,current.name,run.end_request_key]),request_id)


@business_whitelist(methods=['POST'])
@atomic
def query_request(name,method,request_id):
    from rehab.execution_api import _read,_own,public as execution_public
    from rehab.execution_rules import OBSERVATION
    task,order,run=_read(name,True)
    if task.assigned_to!=frappe.session.user or 'Rehab Therapist' not in business_functions():frappe.throw('只能核对本人原执行请求。',frappe.PermissionError)
    if run:_own(task,run)
    if method not in ('start','observe','finish','prepare_finish'):frappe.throw('原请求类型无效。')
    prefix={'start':'execution-start','observe':'execution-observe','finish':'execution-finish','prepare_finish':'execution-draft-prepare'}[method]
    key=request_key(prefix,request_id);status='Not Found';observation=None;request_recorded_at=None;current=latest(run,True) if run else None
    if method=='start' and run:status='Saved' if run.request_key==key else 'Conflict'
    elif method=='observe':
        rows=frappe.db.sql('select name,execution,actor from `tab'+OBSERVATION+'` where request_key=%s limit 1 for update nowait',(key,),as_dict=True)
        if rows:
            if not run or rows[0].execution!=run.name or rows[0].actor!=frappe.session.user:frappe.throw('原请求不属于本次实际执行。',frappe.PermissionError)
            observation=rows[0].name;status='Saved'
    elif method in ('finish','prepare_finish'):
        prior_rows=frappe.db.sql('select name from `tab'+DRAFT+'` where request_key=%s limit 1 for update nowait',(request_key('execution-draft-prepare',request_id),),as_dict=True)
        if prior_rows:
            old=frappe.get_doc(DRAFT,prior_rows[0].name,for_update=True)
            if not run:frappe.throw('原提交与本次执行不一致。')
            raw=checked(bind,old,run)
            if old.status!='Prepared' or old.submission_id!=request_id or not old.recorded_at or old.form_kind not in ('End','Interrupt'):frappe.throw('原提交确认回执不一致，请核对原执行。')
            if run.end_request_key==request_key('execution-finish',request_id):
                flag=old.form_kind=='Interrupt';values=checked(end_values,raw['amount'],raw['unit'],raw['result'],raw['reaction'],flag)
                if run.end_request_digest!=checked(submission_digest,run.name,*values,flag,raw['time_mode'],raw['actual_end'],raw['entry_reason'],raw.get('medical_template','')):frappe.throw('原提交确认内容与已保存的结束事实不一致，请核对原回执。')
            request_recorded_at=str(old.recorded_at)
        if run and run.end_request_key:status='Saved' if run.end_request_key==request_key('execution-finish',request_id) else 'Conflict'
        elif run and current and current.status=='Prepared' and current.submission_id==request_id:status='Prepared'
        elif prior_rows:status='Superseded'
    retry=status=='Prepared' or status=='Not Found' and (method=='start' and not run or method=='observe' and run and run.status=='Running' or method=='prepare_finish' and run and run.status=='Running')
    return dict(status=status,method=method,request_id=request_id,execution=execution_public(run),draft=public(current,run) if run else None,observation=observation,
        request_recorded_at=request_recorded_at,can_retry=bool(retry),server_now=str(now_datetime()),billing_created=False)
