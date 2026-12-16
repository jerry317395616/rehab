"""Minimum-data administration audit views and purpose-bound evidence output."""
from rehab.function_access import business_whitelist
import base64
import csv
import hashlib
import io
import uuid
import frappe
from frappe.utils import get_datetime,now_datetime,add_to_date
from rehab import admin_api as A
from rehab.admin_policy import EVENT,RECORD,COMMAND,canonical,digest,controlled
from rehab.admin_sources import company_scope

SAFE_FIELDS=('name','module','kind','source_name','action','actor_name','event_time','status','revision','company','department','request_id')
DIFF_FIELDS=('status','revision','company','department','reviewer','assigned_to','valid_from','valid_to')


def access(company=None,output=False):
    actor=A.authority('06',company=company)
    if not actor['admin'] and 'Rehab Security Reviewer' not in actor['roles']:
        A.deny('此审计入口仅向获准审计岗位开放。')
    if output and actor['user']!='Administrator' and 'Rehab Audit Exporter' not in actor['roles']:
        A.deny('当前岗位未获独立审计证据输出权限。')
    return actor


def snapshot(event):
    before=A.parsed(event.before_json,{})
    after=A.parsed(event.after_json,{})
    return before,after


def resolved_company(event,before,after):
    company=after.get('company') or before.get('company')
    if event.record:company=frappe.db.get_value(RECORD,event.record,'company') or company
    return company


def visible_event(name):
    actor=access();A.identifier(name)
    event=frappe.get_doc(EVENT,name)
    before,after=snapshot(event)
    company=resolved_company(event,before,after)
    if company:access(company)
    elif not actor['admin']:A.deny('无明确机构的全局审计仅由系统管理岗位核对。')
    return event,before,after


def projection(event,before,after):
    user_name=frappe.db.get_value('User',event.actor,'full_name') or '历史人员'
    return dict(name=event.name,modified=str(event.modified),source_version=str(event.modified),
        module=event.module_code,kind=event.kind,source_name=event.record or after.get('source_name'),
        action=event.action,operation=event.action,subject=event.action,actor_name=user_name,user_name=user_name,
        event_time=str(event.creation),creation=str(event.creation),status=after.get('status') or 'Recorded',
        revision=after.get('revision'),company=resolved_company(event,before,after),
        department=after.get('department'),request_id=event.request_id,
        output_type=after.get('output_type'),scope=after.get('scope'),purpose=after.get('purpose'),
        expires_at=after.get('expires_at'),_source=EVENT,_source_key='audit_outputs' if event.kind=='audit_output' else 'admin_events')


def read(source,name):
    if source not in {'admin_events','audit_outputs'}:A.deny('审计来源无效。')
    event,before,after=visible_event(name)
    if source=='audit_outputs' and event.kind!='audit_output':A.deny('当前事件不是所选输出来源。')
    return projection(event,before,after)


def listing(source,search='',page=1,page_size=20,company=None,department=None,status=None,actor=None,starts_on=None,ends_on=None):
    authority=access(company)
    scope,params=company_scope(company,authority['admin'],alias='r')
    scope=scope.replace('r.company',"coalesce(nullif(r.company,''),nullif(nullif(JSON_UNQUOTE(JSON_EXTRACT(e.after_json,'$.company')),'null'),''),nullif(nullif(JSON_UNQUOTE(JSON_EXTRACT(e.before_json,'$.company')),'null'),''))")
    columns=['name','subject','user_name','source_name','status','creation']
    clauses=[scope];values=list(params)
    if source=='audit_outputs':clauses.append("e.kind='audit_output'")
    if search:
        clauses.append('(e.name like %s or e.record like %s or e.request_id like %s or e.action like %s)')
        values.extend(['%'+str(search)[:100]+'%']*4)
    if actor:clauses.append('e.actor=%s');values.append(A.identifier(actor))
    if department:clauses.append('r.department=%s');values.append(A.identifier(department))
    if starts_on:clauses.append('e.creation>=%s');values.append(get_datetime(starts_on))
    if ends_on:clauses.append('e.creation<=%s');values.append(get_datetime(ends_on))
    if starts_on and ends_on and get_datetime(starts_on)>get_datetime(ends_on):frappe.throw('审计起始时间不能晚于结束时间。')
    if status:clauses.append("JSON_UNQUOTE(JSON_EXTRACT(e.after_json,'$.status'))=%s");values.append(str(status)[:80])
    source_sql=' from `tabRehab Admin Event` e left join `tabRehab Admin Record` r on e.record=r.name where '+' and '.join(clauses)
    total=frappe.db.sql('select count(*)'+source_sql,tuple(values))[0][0]
    names=frappe.db.sql('select e.name'+source_sql+' order by e.creation desc,e.name desc limit %s offset %s',tuple(values+[page_size,(page-1)*page_size]),pluck=True)
    rows=[read(source,name) for name in names]
    labels={'name':'事件号','subject':'实际操作','user_name':'操作者','source_name':'原对象','status':'结果','creation':'发生时间'}
    return dict(rows=rows,total=total,columns=[dict(key=k,title=labels[k]) for k in columns],sources=[EVENT],
        notice='按当前机构权限核对实际审计事件，仅呈现必要元数据；缺失历史不补造。')


def datasets(source,name):
    if source in {'admin_events','audit_outputs'}:
        event,before,after=visible_event(name)
        changes=[dict(field=key,before=before.get(key),after=after.get(key)) for key in DIFF_FIELDS if before.get(key)!=after.get(key)]
        authority=after.get('authorization_snapshot') or {}
        snapshot_rows=[]
        if authority:
            snapshot_rows.append(dict(name='实际岗位',scope='、'.join(authority.get('roles') or []),result='事件发生时记录'))
            for item in authority.get('user_permissions') or []:
                snapshot_rows.append(dict(name=item.get('allow'),scope=item.get('for_value'),result=(item.get('applicable_for') or '原生适用范围')+' · 当时已登记'))
            if authority.get('permissions_truncated'):snapshot_rows.append(dict(name='快照范围',scope='前500项',result='超出条目未随本事件复制，请结合原授权审计核对'))
        rows=[dict(name='原始事件',reference=event.name,purpose=event.action)]
        if event.record:rows.append(dict(name='关联管理对象',reference=event.record,purpose='按当时版本保留前后变化'))
        if event.request_id:rows.append(dict(name='原操作请求',reference=event.request_id,purpose='幂等及回执追溯'))
        return dict(audit_changes=changes,sources=rows,
            authorization_snapshot=snapshot_rows,
            events=[dict(name=event.name,action=event.action,actor_name=frappe.db.get_value('User',event.actor,'full_name'),creation=str(event.creation),request_id=event.request_id)])
    return dict(audit_changes=[],authorization_snapshot=[],sources=[dict(name='原生认证事件',reference=name,purpose='原日志未保存字段差异或授权快照，不补造历史')])


def record_output(action,status,source_name=None,company=None,purpose=None,more=None,request_id=None):
    after=dict(status=status,company=company,source_name=source_name,purpose=purpose,output_type='导出',**(more or {}))
    with controlled():
        return frappe.get_doc(dict(doctype=EVENT,module_code='06',kind='audit_output',action=action,
            actor=frappe.session.user,request_id=request_id or str(uuid.uuid4()),before_json='{}',after_json=canonical(after))).insert(ignore_permissions=True)


def safe_cell(value):
    text=str(value if value is not None else '')
    return "'"+text if text.lstrip().startswith(('=','+','-','@')) else text


def indexed_output(request_id,fingerprint):
    key=digest([frappe.session.user,request_id])
    if not frappe.db.exists(COMMAND,key):return None
    doc=frappe.get_doc(COMMAND,key);receipt=A.parsed(doc.receipt_json,{})
    if doc.request_digest!=fingerprint or not receipt.get('audit_output'):
        frappe.throw('同一请求编号不能用于不同操作或输出内容。')
    return output_receipt(request_id)['receipt']


def index_output(event,request_id,fingerprint,expiry):
    receipt=dict(name=event.name,request_id=request_id,download_ready=True,expires_at=expiry,audit_output=True)
    A.save_doc(frappe.get_doc(dict(doctype=COMMAND,name=digest([frappe.session.user,request_id]),
        actor=frappe.session.user,request_id=request_id,request_digest=fingerprint,receipt_json=canonical(receipt))))
    return receipt


def output_receipt(request_id):
    # An empty lookup must also work for other modules' pending commands.
    name=frappe.db.get_value(EVENT,{'actor':frappe.session.user,'kind':'audit_output','action':'Audit Evidence Generated','request_id':str(request_id)},'name')
    if not name:return dict(found=False,request_id=request_id)
    event=frappe.get_doc(EVENT,name);before,data=snapshot(event)
    if data.get('source')=='admin_record':
        actor=A.authority(data.get('module'))
        if actor['user']!='Administrator' and 'Rehab Audit Exporter' not in actor['roles']:A.deny('缺少独立受控输出权限。')
    else:access(output=True);event,before,data=visible_event(name)
    if data.get('source')=='activity_logs':frappe.get_doc('Activity Log',data['source_name']).check_permission('read')
    elif data.get('source')=='admin_record':A.project(frappe.get_doc(RECORD,data['source_name']))
    else:read(data['source'],data['source_name'])
    return dict(found=True,receipt=dict(request_id=request_id,name=name,download_ready=True,expires_at=data['expires_at'],audit_output=True))


@business_whitelist(methods=['POST'])
@A.atomic
def export_evidence(source,name,expected_version,purpose,request_id):
    actor=access(output=True)
    if source not in {'admin_events','audit_outputs','activity_logs'}:A.deny('该来源不支持受控审计输出。')
    if not isinstance(purpose,str) or not 5<=len(purpose.strip())<=500:frappe.throw('请填写5至500字的实际输出用途。')
    try:uuid.UUID(str(request_id))
    except (ValueError,TypeError,AttributeError):frappe.throw('请求编号无效。')
    if source=='activity_logs':
        from rehab.admin_sources import native_detail,display_users
        native=native_detail('Activity Log',name)
        display_users(native)
        current={k:native.get(k) for k in ('name','modified','creation','operation','status')}
        current.update(source_name=name,actor_name=native.get('user_name'),event_time=native.get('creation'),action=native.get('operation'))
    else:current=read(source,name)
    if not expected_version or str(current['modified'])!=str(expected_version):frappe.throw('审计来源版本不一致，请重新核对。')
    from rehab.role_scope import require_report
    require_report(current.get('company'),whole=True)
    fingerprint=digest(dict(action='audit.export_evidence',source=source,name=name,version=expected_version,purpose=purpose))
    frappe.db.sql('select name from tabUser where name=%s for update',(actor['user'],))
    indexed=indexed_output(request_id,fingerprint)
    if indexed:return indexed
    prior=frappe.db.get_value(EVENT,{'actor':actor['user'],'kind':'audit_output','request_id':request_id},'name')
    if prior:
        event=frappe.get_doc(EVENT,prior);saved=A.parsed(event.after_json,{})
        if saved.get('request_digest')!=fingerprint:frappe.throw('同一请求编号不能变更输出内容。')
        return dict(name=prior,request_id=request_id,download_ready=True,expires_at=saved['expires_at'],audit_output=True)
    buffer=io.StringIO(newline='');writer=csv.writer(buffer);writer.writerow(SAFE_FIELDS)
    writer.writerow([safe_cell(current.get(key)) for key in SAFE_FIELDS])
    content=buffer.getvalue().encode('utf-8-sig')
    expiry=str(add_to_date(now_datetime(),hours=1))
    event=record_output('Audit Evidence Generated','Ready',name,current.get('company'),purpose,dict(
        source=source,source_version=expected_version,scope='选定单一事件元数据',fields=list(SAFE_FIELDS),mask='不输出患者正文、明文凭据及原始报文',
        expires_at=expiry,request_digest=fingerprint,content_base64=base64.b64encode(content).decode(),content_hash=hashlib.sha256(content).hexdigest()),request_id)
    return index_output(event,request_id,fingerprint,expiry)


@business_whitelist(methods=['POST'])
@A.atomic
def export_record(module,name,expected_version,purpose,request_id):
    actor=A.authority(A.section(module))
    if actor['user']!='Administrator' and 'Rehab Audit Exporter' not in actor['roles']:A.deny('缺少独立受控输出权限。')
    A.identifier(name)
    doc=frappe.get_doc(RECORD,name);projected=A.project(doc)
    if doc.module_code!=module or str(doc.modified)!=str(expected_version):frappe.throw('当前结果版本已变化，请重新核对。')
    if not isinstance(purpose,str) or not 5<=len(purpose.strip())<=500:frappe.throw('请填写5至500字的实际输出用途。')
    try:uuid.UUID(str(request_id))
    except (ValueError,TypeError,AttributeError):frappe.throw('请求编号无效。')
    result=projected['result'];data=projected['data']
    if doc.kind=='dictionary_import':
        if result.get('source_digest')!=digest(data):frappe.throw('当前批次尚未生成有效预校验，请重新校验。')
        columns=('row','code','label','valid','errors')
        rows=[row for row in result.get('preview') or [] if not row.get('valid')]
        scope='选定字典批次预校验异常行'
    elif doc.kind=='rule':
        if result.get('simulation_digest')!=digest(data):frappe.throw('当前规则尚未完成此版模拟。')
        columns=('row','expected','actual','passed','reason');rows=result.get('rows') or []
        scope='选定规则版本模拟结论，不含原始样例输入'
    else:frappe.throw('此管理记录尚无受控结果导出格式，请使用原专业输出入口。')
    if len(rows)>500:frappe.throw('结果超过单次受控输出范围。')
    from rehab.role_scope import require_report
    require_report(doc.get('company'),whole=True)
    fingerprint=digest(dict(action='audit.export_record',module=module,name=name,version=expected_version,purpose=purpose))
    frappe.db.sql('select name from tabUser where name=%s for update',(actor['user'],))
    indexed=indexed_output(request_id,fingerprint)
    if indexed:return indexed
    prior=frappe.db.get_value(EVENT,{'actor':actor['user'],'kind':'audit_output','request_id':request_id},'name')
    if prior:
        saved=A.parsed(frappe.get_doc(EVENT,prior).after_json,{})
        if saved.get('request_digest')!=fingerprint:frappe.throw('同一请求号不能用于不同输出内容。')
        return dict(name=prior,request_id=request_id,download_ready=True,expires_at=saved['expires_at'],audit_output=True)
    buffer=io.StringIO(newline='');writer=csv.writer(buffer);writer.writerow(columns)
    for row in rows:writer.writerow([safe_cell('；'.join(map(str,row.get(k) or [])) if isinstance(row.get(k),list) else row.get(k)) for k in columns])
    content=buffer.getvalue().encode('utf-8-sig');expiry=str(add_to_date(now_datetime(),hours=1))
    event=record_output('Audit Evidence Generated','Ready',name,doc.company,purpose,dict(
        source='admin_record',module=module,source_version=expected_version,scope=scope,fields=list(columns),
        expires_at=expiry,request_digest=fingerprint,content_base64=base64.b64encode(content).decode(),content_hash=hashlib.sha256(content).hexdigest()),request_id)
    return index_output(event,request_id,fingerprint,expiry)


@business_whitelist(methods=['GET'])
def download(name):
    A.identifier(name)
    event=frappe.get_doc(EVENT,name);before,data=snapshot(event)
    if data.get('source')=='admin_record':
        actor=A.authority(data.get('module'))
        if actor['user']!='Administrator' and 'Rehab Audit Exporter' not in actor['roles']:A.deny('缺少独立受控输出权限。')
        A.project(frappe.get_doc(RECORD,data['source_name']))
    else:access(output=True);event,before,data=visible_event(name)
    if event.actor!=frappe.session.user or event.kind!='audit_output' or event.action!='Audit Evidence Generated':A.deny('当前输出不属于本人获准的审计请求。')
    if get_datetime(data.get('expires_at'))<=now_datetime():frappe.throw('此证据输出链接已过期，请按当前权限重新申请。')
    if data['source']=='activity_logs':
        frappe.get_doc('Activity Log',data['source_name']).check_permission('read')
    elif data['source']=='admin_record':A.project(frappe.get_doc(RECORD,data['source_name']))
    else:read(data['source'],data['source_name'])
    from rehab.role_scope import require_report
    require_report(data.get('company'),whole=True)
    content=base64.b64decode(data['content_base64'])
    if hashlib.sha256(content).hexdigest()!=data['content_hash']:frappe.throw('输出完整性校验失败。')
    record_output('Audit Evidence Downloaded','Downloaded',event.name,data.get('company'),data['purpose'],
        dict(scope=data['scope'],fields=data['fields'],content_hash=data['content_hash']))
    frappe.db.commit()
    frappe.local.response.filename='audit-evidence-'+event.name+'.csv'
    frappe.local.response.filecontent=content;frappe.local.response.type='download';frappe.local.response.display_content_as='attachment'


def record_denied_response(response,request):
    """Persist only refusal metadata after a denied transaction, never request content."""
    if response.status_code!=403 or frappe.session.user=='Guest':return
    method=(getattr(frappe.local,'form_dict',None) or {}).get('cmd') or request.path.rsplit('/method/',1)[-1]
    if not method.startswith('rehab.'):return
    if not frappe.db.exists('DocType',EVENT):return
    # A denied operation must not commit earlier partial mutations with its audit.
    frappe.db.rollback()
    user=frappe.session.user
    permissions=frappe.get_all('User Permission',filters={'user':user},fields=['allow','for_value','applicable_for'],order_by='name',limit_page_length=501)
    roles=frappe.get_all('Has Role',filters={'parent':user,'parenttype':'User'},pluck='role')
    if roles:roles=list(set(roles)-set(frappe.get_all('Role',filters={'name':['in',roles],'disabled':1},pluck='name')))
    after=dict(status='Denied',method=method[:140],scope='拒绝事件元数据',purpose='记录拒绝结果，不保存请求载荷或未授权对象',
        authorization_snapshot=dict(actor=user,roles=sorted(roles),user_permissions=permissions[:500],permissions_truncated=len(permissions)>500))
    output=any(word in method for word in ('export','download','print'))
    with controlled():
        frappe.get_doc(dict(doctype=EVENT,module_code='06',kind='audit_output' if output else 'access_denial',action='Permission Denied',
            actor=user,request_id=str(uuid.uuid4()),before_json='{}',after_json=canonical(after))).insert(ignore_permissions=True)
    frappe.db.commit()
