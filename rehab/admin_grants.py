"""Source-owned temporary native data permissions, with synchronous expiry checks."""
import json
import frappe
from frappe.utils import get_datetime, now_datetime
from rehab.admin_policy import RECORD, EVENT, canonical, controlled, digest,identifier

ALLOWS={'Company','Medical Department','Patient'}
FIELDS=('user','allow','for_value','applicable_for','apply_to_all_doctypes')

def rows(user):
    result=frappe.get_all(RECORD,filters={'kind':['in',['temporary_access','cover_access','export_permission']],'assigned_to':user,'status':'Active'},fields=['name','kind','status','valid_from','valid_to','result_json'],limit_page_length=201)
    if len(result)>200:frappe.throw('临时授权记录超过核对上限，请联系权限管理人员归并核验。',frappe.PermissionError)
    return result

def activate(record,data,user):
    now=now_datetime()
    if not record.valid_from or not record.valid_to or get_datetime(record.valid_to)<=now:frappe.throw('授权有效期已过，不能生效。')
    if get_datetime(record.valid_from)>now:frappe.throw('当前尚未到授权开始时间，请在生效窗口内确认。')
    scope=data.get('grant_scope')
    if not isinstance(scope,list) or not scope or len(scope)>100:frappe.throw('须逐项指定原生数据范围，不能仅凭范围说明授予访问权限。')
    if record.kind=='cover_access':
        tasks=data.get('tasks') or []
        if not tasks:frappe.throw('代班须关联具体任务并完成本人交接。')
        for item in tasks:
            task=frappe.get_doc('Rehab Treatment Task',item.get('task'));task.check_permission('read')
            if task.assigned_to!=user:frappe.throw('尚有任务未由代班本人接收，请先完成受控转派交接。')
    granted=[];seen=set()
    for item in scope:
        if not isinstance(item,dict):frappe.throw('授权范围行格式无效。')
        allow=item.get('allow');value=item.get('for_value');applicable=item.get('applicable_for') or ''
        identifier(allow,'授权类型');identifier(value,'授权记录');identifier(applicable,'适用业务')
        if allow not in ALLOWS or not value:frappe.throw('授权仅支持明确的机构、科室或患者原生记录。')
        if applicable.startswith('Rehab Admin ') or not (applicable.startswith('Rehab ') or applicable in {'Patient','Therapy Plan','Therapy Session','Patient Encounter'}):frappe.throw('适用对象须为具体的康复业务类型，不能扩大到系统管理或所有业务。')
        if not frappe.db.exists('DocType',applicable):frappe.throw('适用业务来源不存在。')
        meta=frappe.get_meta(applicable)
        if allow!=applicable and not any(field.fieldtype=='Link' and field.options==allow and not field.ignore_user_permissions for field in meta.fields):frappe.throw('适用业务没有受原生权限控制的此类关联，不能登记无实际作用的数据范围。')
        if allow=='Company' and value!=record.company:frappe.throw('机构范围必须属于本次审批机构，跨机构须分别核验。')
        if not frappe.has_permission(applicable,'read',user=user):frappe.throw('人员尚无此业务读取岗位，临时数据范围不授予业务角色。')
        if (allow,value,applicable) in seen:frappe.throw('授权范围存在重复行。')
        seen.add((allow,value,applicable))
        target=frappe.get_doc(allow,value);target.check_permission('read')
        native=frappe.get_all('User Permission',filters={'user':user,'allow':allow},fields=['name','for_value','applicable_for','apply_to_all_doctypes'],limit_page_length=1001)
        if len(native)>1000:frappe.throw('原生数据范围超过完整核对上限，请先核对权限配置。')
        relevant=[p for p in native if p.apply_to_all_doctypes or not p.applicable_for or p.applicable_for==applicable]
        # In Frappe, absence of a whitelist means no User Permission restriction.
        # Adding its first row would narrow other legitimate access, not grant it.
        if not relevant:
            granted.append(dict(name=None,owned=False,source_owned=False,already_unrestricted=True,fields=dict(user=user,allow=allow,for_value=value,applicable_for=applicable),notice='该原生数据维度没有额外范围限制，未新增限制行；临床角色和原有业务守卫继续核验。'))
            continue
        broad=next((p for p in relevant if p.for_value==value and (p.apply_to_all_doctypes or not p.applicable_for)),None)
        if broad:
            granted.append(dict(name=None,reference=broad.name,owned=False,source_owned=False,already_allowed=True,fields=dict(user=user,allow=allow,for_value=value,applicable_for=applicable),notice='既有原生范围已覆盖该记录，本申请未修改或持有原有授权。'))
            continue
        filters=dict(user=user,allow=allow,for_value=value,applicable_for=applicable,apply_to_all_doctypes=0 if applicable else 1)
        existing=frappe.db.get_value('User Permission',filters,'name')
        owned=False;source_owned=False;origin=None
        if not existing:
            permission=frappe.get_doc(dict(doctype='User Permission',**filters));permission.insert();existing=permission.name;owned=True;source_owned=True;origin=record.name
        else:
            for previous in rows(user):
                previous_grants=json.loads(previous.result_json or '{}').get('activation',{}).get('grants',[])
                for item in previous_grants:
                    if item.get('name')==existing and (item.get('owned') or item.get('source_owned')) and item.get('digest')==digest(filters):source_owned=True;origin=item.get('origin') or previous.name
        granted.append(dict(name=existing,owned=owned,source_owned=source_owned,origin=origin,fields=filters,digest=digest(filters)))
    frappe.clear_cache(user=user)
    return dict(user=user,grants=granted,role_assignment=False,clinical_signing_granted=False,notice='已按现有原生范围核对；仅在已有范围限制时新增所列业务范围，不收窄原有权限。临床角色、敏感字段、输出权限和本人任务接收仍独立核验。')

def revoke(record):
    if record.kind=='export_permission':
        from rehab.admin_v11_commands import revoke_output
        return revoke_output(record)
    user=record.assigned_to
    if not user:return
    activation=json.loads(record.result_json or '{}').get('activation') or {}
    selected=activation.get('grants') or []
    all_rows=rows(user);now=now_datetime()
    active_refs=set()
    for row in all_rows:
        grant=json.loads(row.result_json or '{}').get('activation') or {}
        for item in grant.get('grants') or []:
            if row.name!=record.name and row.status=='Active' and row.valid_from and row.valid_to and get_datetime(row.valid_from)<=now<get_datetime(row.valid_to):active_refs.add(item['name'])
    for item in selected:
        name=item.get('name')
        original=item if item.get('owned') or item.get('source_owned') else None
        if not original or name in active_refs or not frappe.db.exists('User Permission',name):continue
        current=frappe.db.get_value('User Permission',name,list(FIELDS),as_dict=True)
        current.applicable_for=current.applicable_for or ''
        if digest(dict(current))!=original['digest']:continue  # preserve independently amended hospital authority
        frappe.delete_doc('User Permission',name,ignore_permissions=True)
    frappe.clear_cache(user=user)

def expire_current_session():
    request=getattr(frappe.local,'request',None)
    user=getattr(getattr(frappe.local,'session',None),'user',None)
    if user in {None,'Guest'} or (request and request.path.startswith('/assets/')):return
    if not frappe.db.exists('DocType',RECORD):return
    now=now_datetime()
    changed=False
    for row in rows(user):
        if row.status!='Active' or not row.valid_to or get_datetime(row.valid_to)>now:continue
        doc=frappe.get_doc(RECORD,row.name,for_update=True)
        if doc.status!='Active':continue
        revoke(doc)
        changed=True
        with controlled():
            doc.status='Revoked';doc.revision=int(doc.revision or 0)+1;doc.save(ignore_permissions=True)
            frappe.get_doc(dict(doctype=EVENT,record=doc.name,module_code='02',kind=doc.kind,action='Expired',actor=user,request_id='expiry:'+str(now),before_json=canonical({'status':'Active'}),after_json=canonical({'status':'Revoked','expired_at':str(now)}),note='按原申请有效期自动收回，其他合法授权保留。')).insert(ignore_permissions=True)
    # Expiry must survive a denied read-only request or an unrelated later failure.
    if changed:frappe.db.commit()
