"""Source-bound remote-session registration and inspection-to-incident evidence.

No remote command is executed and no external recording is claimed as viewed.
All changes run inside admin_api's versioned, actor-bound atomic command.
"""
from rehab.function_access import business_functions
import hashlib
import json
import uuid
from urllib.parse import urlsplit
import frappe
from frappe.utils import now_datetime,get_datetime,cint
from rehab.admin_policy import RECORD,COMMAND,EVENT,canonical,digest,required,identifier,OPS_ROLES,TECH_ROLES

CHECK_STATES={'Pass','Fail','NotApplicable','NotChecked'}
FEEDBACK_KINDS={'security_issue','inspection','incident','handover'}
DRAFT_FIELDS={'reason','evidence_reference','inspection_checks','change_approval_reference','implementation_reference','selftest_reference','classified_evidence','report_date'}


def result(doc):return json.loads(doc.result_json or '{}')
def denied(message):frappe.throw(message,frappe.PermissionError)
def retain(doc,**values):doc.result_json=canonical({**result(doc),**values})


def own(doc,a):
    if doc.assigned_to!=a['user']:denied('仅本单实际责任人本人可以登记实施及巡检结果。')
    if not frappe.db.get_value('User',a['user'],'enabled'):denied('实际责任人账号已停用。')


def linked_incident(name,company,department=None,lock=False):
    from rehab import admin_api as A
    identifier(name,'关联工单');doc=frappe.get_doc(RECORD,name,for_update=lock);A.project(doc)
    if doc.kind!='incident' or doc.company!=company or department and doc.department and doc.department!=department:
        denied('关联对象须为当前机构、适用科室内的真实行政故障工单。')
    return doc


def evidence_files(doc,names=None):
    from rehab.admin_evidence import has_pdf,readable_pdf
    if not has_pdf(doc):frappe.throw('请上传属于当前记录和当前计划版本的实际PDF证据。')
    current=digest(json.loads(doc.data_json or '{}'));attachments=result(doc).get('attachments') or []
    valid={}
    for row in attachments:
        if row.get('data_digest')!=current:continue
        if not isinstance(row.get('name'),str) or not frappe.db.exists('File',row['name']):continue
        file=frappe.get_doc('File',row['name'])
        if file.attached_to_doctype!=RECORD or file.attached_to_name!=doc.name or not file.is_private:continue
        try:content=file.get_content()
        except (OSError,frappe.DoesNotExistError):continue
        if readable_pdf(content) and hashlib.sha256(content).hexdigest()==row.get('sha256'):valid[file.name]=row
    if names:
        if any(name not in valid for name in names):frappe.throw('分类证据必须选取本单当前版本已上传且完整性通过的私有PDF。')
        return [valid[name] for name in names]
    if not valid:frappe.throw('没有完整可读的当前版本PDF证据。')
    return list(valid.values())


def plan_checks(data):
    rows=data.get('checks')
    if not isinstance(rows,list) or not 1<=len(rows)<=100:frappe.throw('请配置1至100个有稳定标识的巡检项目。')
    clean=[];seen=set()
    for row in rows:
        if not isinstance(row,dict):frappe.throw('巡检项目格式无效。')
        identifier(row.get('key'),'检查项标识');identifier(row.get('name'),'检查项名称')
        if row['key'] in seen:frappe.throw('同一巡检计划的检查项标识不能重复。')
        seen.add(row['key']);clean.append(dict(key=row['key'],name=row['name']))
    return clean


def inspection_checks(doc,data,submitted,complete):
    expected={row['key']:row for row in plan_checks(data)}
    if not isinstance(submitted,list) or len(submitted)>100:frappe.throw('请逐项登记实际巡检结果。')
    seen=set();clean=[]
    for row in submitted:
        if not isinstance(row,dict) or row.get('key') not in expected or row['key'] in seen:frappe.throw('巡检结果包含重复项或其他计划的检查项。')
        key=row['key'];seen.add(key);state=row.get('state') or 'NotChecked'
        if state not in CHECK_STATES:frappe.throw('检查结论只能为正常、异常、不适用或未检查。')
        value={k:row.get(k) for k in ('evidence','reason','occurred_at','problem_key','existing_issue','responsible','severity')}
        value.update(key=key,name=expected[key]['name'],state=state)
        if complete:
            if state=='NotChecked':frappe.throw('未检查项目不能按正常提交，请完成实际检查。')
            if state=='NotApplicable':required(row,'reason')
            else:required(row,'evidence')
            if state=='Fail':
                required(row,'problem_key','occurred_at','responsible','severity');identifier(row['problem_key'],'同一故障标识')
                if row['severity'] not in {'紧急','高','中','低'}:frappe.throw('请选择实际故障级别。')
                when=get_datetime(row['occurred_at'])
                if when>now_datetime():frappe.throw('异常发生时间不能晚于当前时间。')
                staff=frappe.db.get_value('User',row['responsible'],['enabled','user_type'],as_dict=True)
                if not staff or not staff.enabled or staff.user_type!='System User':frappe.throw('新故障须指定已启用的院内实际处理人员。')
        if row.get('existing_issue'):linked_incident(row['existing_issue'],doc.company,doc.department)
        clean.append(value)
    if complete and seen!=set(expected):frappe.throw('巡检报告必须包含计划内全部检查项。')
    return clean


def controlled_recording_url(value):
    if not value:return None
    if not isinstance(value,str) or len(value)>2000 or any(ord(c)<32 for c in value):frappe.throw('录像关联地址无效。')
    parsed=urlsplit(value)
    allowed=frappe.conf.get('rehab_admin_recording_hosts') or []
    if not isinstance(allowed,list) or parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443) or parsed.hostname not in allowed:
        frappe.throw('只允许院方预先核准域名的HTTPS录像地址；平台尚未配置时请先保存真实录像证据编号。')
    return value


def remote_plan(doc,data):
    from rehab.admin_policy import validate_payload
    validate_payload('remote_session',data)
    incident=linked_incident(data['related_incident'],doc.company,doc.department)
    if data['access_mode']=='Repair' and incident.status in {'Completed','Revoked'}:frappe.throw('已关闭工单不能直接授权新的配置修复，请先登记实际待处理问题。')
    user=data['responsible'];roles=set(business_functions(user))
    if not (roles&(OPS_ROLES|TECH_ROLES)) and user!='Administrator':frappe.throw('运维实际责任人须具有当前院内运维或系统管理岗位。')
    if data.get('reviewer')==user:frappe.throw('会话实际操作者不能批准自己的远程会话范围。')
    return incident


def approved_remote(doc,data,a):
    remote_plan(doc,data);own(doc,a)
    if not doc.reviewed_by or doc.reviewed_by in {doc.created_by,doc.last_edited_by,doc.assigned_to} or not doc.reviewed_at:
        denied('远程会话须关联独立批准人及真实批准时间，不能借用本人或其他会话的授权。')
    if not frappe.db.get_value('User',doc.reviewed_by,'enabled'):denied('原会话批准人已停用，请重新核验独立批准。')
    return dict(record=doc.name,approved_by=doc.reviewed_by,approved_at=str(doc.reviewed_at),scope=data['scope'],
        access_mode=data['access_mode'],valid_from=data['valid_from'],valid_to=data['valid_to'],data_digest=digest(data))


def claim(key,doc,payload):
    from rehab import admin_api as A
    if frappe.db.exists(COMMAND,key):
        existing=frappe.get_doc(COMMAND,key)
        if existing.record!=doc.name or existing.request_digest!=digest(payload):frappe.throw('同一实际会话编号已关联其他批准单或不同证据，不能重复登记。')
        return True
    A.save_doc(frappe.get_doc(dict(doctype=COMMAND,name=key,actor=frappe.session.user,request_id='operations:'+key[:32],
        request_digest=digest(payload),record=doc.name,receipt_json=canonical(payload))))
    return False


def remote(doc,action,data,extra,a):
    if action=='submit':remote_plan(doc,data);return None
    if action=='approve':
        remote_plan(doc,data)
        if a['user']==doc.assigned_to:denied('实际会话操作者不能批准自己的授权。')
        return None
    if action=='start':
        if doc.status!='Approved':frappe.throw('仅独立批准后的会话可以开始登记。')
        approval=approved_remote(doc,data,a);at=now_datetime()
        if not get_datetime(data['valid_from'])<=at<=get_datetime(data['valid_to']):frappe.throw('当前时间不在本会话批准窗口内。')
        return dict(status='In Progress',result=dict(remote_approval=approval,remote_started=dict(actor=a['user'],at=str(at)),
            provider_status='NotConfigured',remote_connection_opened=False,recording_viewed=False))
    if action=='record_remote_session':
        if doc.status!='In Progress':frappe.throw('仅已开始登记的本人会话可以保存实际结束记录。')
        approval=approved_remote(doc,data,a)
        required(extra,'session_id','started_at','finished_at','recording_reference','evidence_reference','reason')
        identifier(extra['session_id'],'真实外部会话编号');identifier(extra['recording_reference'],'真实录像证据编号')
        started=get_datetime(extra['started_at']);finished=get_datetime(extra['finished_at'])
        if not get_datetime(data['valid_from'])<=started<=finished<=get_datetime(data['valid_to']) or finished>now_datetime() or started<get_datetime(doc.reviewed_at):frappe.throw('实际会话须在独立批准后的本次窗口内发生，不能填写未来时间或借用其他会话窗口。')
        files=evidence_files(doc);url=controlled_recording_url(extra.get('recording_url'))
        entry=dict(session_id=extra['session_id'],provider=data['provider'],operator=a['user'],started_at=str(started),finished_at=str(finished),
            recording_reference=extra['recording_reference'],recording_url=url,evidence_reference=extra['evidence_reference'],reason=extra['reason'],
            approval=approval,related_incident=data['related_incident'],files=[row['name'] for row in files],
            provider_status='NotConfigured',recording_viewed=False,recording_verified=False,external_connection_opened=False)
        frappe.db.sql('select name from tabCompany where name=%s for update',(doc.company,))
        claim(digest(['admin-v11-remote-session',doc.company,data['provider'],entry['session_id']]),doc,entry)
        return dict(status='Pending Verification',result=dict(remote_session=entry))
    if action=='verify_remote_session':
        if doc.status!='Pending Verification' or not result(doc).get('remote_session'):frappe.throw('仅实际会话登记后的记录可以独立核验。')
        if doc.reviewer!=a['user'] or a['user'] in {doc.created_by,doc.last_edited_by,doc.assigned_to} or not (a['admin'] or 'Rehab Security Reviewer' in a['roles']):denied('须由本批准单指定的独立审核人核验登记和证据关联。')
        required(extra,'reason','evidence_reference');evidence_files(doc)
        return dict(status='Completed',result=dict(remote_registration_verified=dict(actor=a['user'],at=str(now_datetime()),reason=extra['reason'],evidence_reference=extra['evidence_reference']),
            provider_status='NotConfigured',recording_viewed=False,recording_verified=False))
    if action in {'activate','feedback','verify'}:frappe.throw('会话授权不能启动外部连接；请使用实际会话登记及独立登记核验入口。')
    return None


def inspection_issue(doc,data,extra,a):
    from rehab import admin_api as A
    if doc.status not in {'Pending Verification','Completed'}:frappe.throw('请先提交完整实际巡检报告，再关联该次异常的原工单。')
    own(doc,a);required(extra,'check_key','reason')
    report=result(doc).get('inspection_report') or {};checks=report.get('checks') or []
    if report.get('data_digest')!=digest(data):frappe.throw('巡检报告与计划版本不一致。')
    item=next((row for row in checks if row['key']==extra['check_key']),None)
    if not item or item['state'] not in {'Pass','Fail'} or item['state']=='Pass' and not item.get('existing_issue'):frappe.throw('请选择实际异常，或选择已有工单的恢复核对项。')
    files=evidence_files(doc);frappe.db.sql('select name from tabCompany where name=%s for update',(doc.company,))
    problem_key=item.get('problem_key');key=digest(['admin-v11-inspection-problem',doc.company,problem_key]) if problem_key else None
    linked=item.get('existing_issue');created=False
    if key and frappe.db.exists(COMMAND,key):
        previous=json.loads(frappe.get_doc(COMMAND,key).receipt_json)
        if linked and linked!=previous['incident']:frappe.throw('同一故障标识已关联其他原工单，请重新核对，不能分裂重复问题。')
        linked=previous['incident']
    if linked:target=linked_incident(linked,doc.company,doc.department,True)
    else:
        if item['state']!='Fail' or not problem_key:frappe.throw('新问题须有明确异常事实和同一故障标识。')
        payload=dict(title='巡检异常 · '+item['name'],company=doc.company,department=doc.department,
            channel='院内工单',severity=item['severity'],responsible=item['responsible'],occurred_at=item['occurred_at'],scope=data['scope'],
            reason=item['evidence'],source_inspection=doc.name,source_check=item['key'],problem_key=problem_key)
        receipt=A.command('07','incident','save',str(uuid.uuid5(uuid.NAMESPACE_URL,key)),data=payload)
        target=frappe.get_doc(RECORD,receipt['name'],for_update=True);created=True
    if key and not frappe.db.exists(COMMAND,key):
        A.save_doc(frappe.get_doc(dict(doctype=COMMAND,name=key,actor=a['user'],request_id='inspection-problem:'+key[:32],request_digest=digest([doc.company,problem_key]),record=target.name,
            receipt_json=canonical(dict(company=doc.company,problem_key=problem_key,incident=target.name)))))
    fingerprint=digest([doc.name,report['digest'],item['key'],target.name]);current=result(target);links=current.get('inspection_evidence') or []
    if not any(row.get('key')==fingerprint for row in links):
        before=A.project(target)
        links.append(dict(key=fingerprint,inspection=doc.name,check_key=item['key'],name=item['name'],state=item['state'],evidence=item['evidence'],
            report_digest=report['digest'],source_record=doc.name,files=[row['name'] for row in files],actor=a['user'],at=str(now_datetime()),reason=extra['reason']))
        target.result_json=canonical({**current,'inspection_evidence':links});target.revision=cint(target.revision)+1;A.save_doc(target)
        A.append_event(target,'Inspection evidence linked',str(uuid.uuid5(uuid.NAMESPACE_URL,fingerprint)),before,'追加本次巡检真实证据；原工单状态及受理责任不改变。')
    transfers=result(doc).get('inspection_issues') or {}
    transfers[item['key']]=dict(incident=target.name,incident_status=target.status,created=created,evidence_key=fingerprint)
    return dict(result=dict(inspection_issues=transfers,related_incident=target.name,incident_created=created,
        incident_accepted=False,notice='已登记待受理故障草稿。' if created else '已向原工单追加或复用同一检查证据；未重复建单或代替受理。'))


def handle(doc,action,data,extra,a):
    if doc.kind=='remote_session':return remote(doc,action,data,extra,a)
    if action=='save_feedback':
        if doc.kind not in FEEDBACK_KINDS or doc.status!='In Progress':frappe.throw('仅本人处理中的问题、巡检或交接可保存实施反馈草稿。')
        own(doc,a)
        if set(extra)-DRAFT_FIELDS:frappe.throw('反馈草稿包含不属于本次实施的字段。')
        values={key:value for key,value in extra.items() if key in DRAFT_FIELDS}
        if doc.kind=='inspection' and 'inspection_checks' in values:values['inspection_checks']=inspection_checks(doc,data,values['inspection_checks'],False)
        return dict(status=doc.status,result=dict(feedback_draft={**result(doc).get('feedback_draft',{}),**values,'actor':a['user'],'at':str(now_datetime()),'data_digest':digest(data)}))
    if doc.kind=='inspection' and action=='submit':plan_checks(data)
    if doc.kind in FEEDBACK_KINDS and action=='feedback':
        if doc.status!='In Progress':frappe.throw('仅处理中的本单可以正式提交实施反馈。')
        own(doc,a)
        draft=result(doc).get('feedback_draft') or {}
        if draft and draft.get('data_digest')!=digest(data):frappe.throw('反馈草稿的计划版本已变化，请重新核对。')
        values={key:value for key,value in draft.items() if key in DRAFT_FIELDS};values.update(extra);extra.update(values)
        if doc.kind=='security_issue':
            required(values,'change_approval_reference','implementation_reference','selftest_reference','classified_evidence')
            categories=values['classified_evidence']
            if not isinstance(categories,dict) or set(categories)!={'change_approval','implementation','selftest'} or not all(isinstance(v,str) and v for v in categories.values()) or len(set(categories.values()))!=3:frappe.throw('请分别选择变更批准、实施记录、自测结果三份分类PDF证据。')
            evidence_files(doc,list(categories.values()));retain(doc,implementation_details={key:values[key] for key in ('change_approval_reference','implementation_reference','selftest_reference','classified_evidence')})
        if doc.kind=='inspection':
            checked=inspection_checks(doc,data,values.get('inspection_checks'),True);files=evidence_files(doc)
            report=dict(checks=checked,data_digest=digest(data),actor=a['user'],at=str(now_datetime()),files=[row['name'] for row in files])
            report['digest']=digest(report);retain(doc,inspection_report=report)
        return None
    if action=='inspection_issue':
        if doc.kind!='inspection':frappe.throw('请选择真实巡检报告。')
        return inspection_issue(doc,data,extra,a)
    return None


def datasets(doc):
    data=json.loads(doc.data_json or '{}');current=result(doc);out={}
    if doc.kind=='remote_session':
        entry=current.get('remote_session') or {};approval=current.get('remote_approval') or {}
        event=frappe.db.get_value(EVENT,{'record':doc.name},'name',order_by='creation desc')
        context={**data,'approval_reference':approval.get('record') or (doc.name if doc.reviewed_by else '尚未独立批准'),
            'recording_reference':entry.get('recording_reference') or '尚未登记','provider_status':'NotConfigured','recording_viewed':False}
        out['context']=[dict(field=k,value=v) for k,v in context.items() if not isinstance(v,(dict,list))]
        recording_url=entry.get('recording_url')
        if recording_url:
            try:recording_url=controlled_recording_url(recording_url)
            except (frappe.ValidationError,ValueError):recording_url=None
        out['remote_sessions']=[dict(name=entry['session_id'],admin_record=doc.name,scope=('只读诊断' if data['access_mode']=='ReadOnly' else '配置修复')+' / '+data['scope'],
            evidence_reference=entry['recording_reference'],related_incident=data['related_incident'],audit_event=event,recording_url=recording_url,
            provider_status='NotConfigured',recording_viewed=False,recording_verified=False,status='已登记，外平台未核验')] if entry else []
    if doc.kind=='inspection':
        checks=current.get('inspection_report',{}).get('checks') or current.get('feedback_draft',{}).get('inspection_checks') or data.get('checks') or []
        out['checks']=[dict(row,state=row.get('state') or 'NotChecked') for row in checks]
        links=current.get('inspection_issues') or {}
        out['impact']=[dict(name=row.get('name'),check_key=row.get('key'),existing_issue=links.get(row.get('key'),{}).get('incident') or row.get('existing_issue'),
            related_incident=links.get(row.get('key'),{}).get('incident') or row.get('existing_issue'),next_action='复用原工单并追加证据' if links.get(row.get('key')) or row.get('existing_issue') else '登记待受理故障草稿',state=row.get('state')) for row in checks if row.get('state')=='Fail' or row.get('existing_issue')]
    if doc.kind=='incident':out['inspection_evidence']=current.get('inspection_evidence') or []
    if current.get('feedback_draft'):out['feedback_draft']=current['feedback_draft']
    return out
