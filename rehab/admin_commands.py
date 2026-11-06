"""Explicit activation adapters; absence of an external adapter is a blocked state."""
import json
import frappe
from frappe.utils import get_datetime, now_datetime
from rehab.admin_policy import CLINICAL_ROLES, SAFE_ROLES, required,digest,identifier

def native_doc(doctype, values, name=None):
    doc=frappe.get_doc(doctype,name) if name else frappe.new_doc(doctype)
    doc.check_permission('write' if name else 'create')
    for key,value in values.items():
        if not frappe.get_meta(doctype).has_field(key):frappe.throw('当前原生版本不支持此字段，请先核对适配：'+key)
        doc.set(key,value)
    doc.save() if name else doc.insert()
    return doc

def staff_user(staff):
    if frappe.db.exists('Healthcare Practitioner',staff):
        doc=frappe.get_doc('Healthcare Practitioner',staff);doc.check_permission('read')
        if not doc.user_id:frappe.throw('该医务人员尚未绑定院内账号。')
        return doc.user_id
    if not frappe.db.exists('User',staff):frappe.throw('工作人员不存在。')
    frappe.get_doc('User',staff).check_permission('read')
    return staff

def activate(record,data,actor):
    kind=record.kind
    from rehab.admin_v11_commands import activate_source_change,activate_staff_change
    changed=activate_source_change(record,data,actor)
    if changed is not None:return changed
    if kind=='staff_change':
        changed=activate_staff_change(record,data,actor)
        if changed is not None:return changed
    if kind=='onboarding':
        if not actor['admin']:frappe.throw('仅账号管理岗位可创建工作人员账号。',frappe.PermissionError)
        required(data,'email','full_name')
        if frappe.db.exists('User',data['email']):frappe.throw('此账号已存在，请核对原人员绑定，不得重复创建。')
        parts=data['full_name'].split(' ',1)
        user=native_doc('User',dict(email=data['email'],first_name=parts[0],last_name=parts[1] if len(parts)>1 else '',enabled=1,user_type='System User',send_welcome_email=0))
        return dict(doctype='User',name=user.name,notice='账号已登记，尚未分配临床角色；登录凭据由医院身份管理流程处理。')
    if kind=='identity':
        if not actor['admin']:frappe.throw('仅账号管理岗位可纠正绑定。',frappe.PermissionError)
        required(data,'staff','user','evidence_reference','expected_source_version')
        # Lock the selected account so competing bindings cannot both succeed.
        frappe.db.sql('select name from tabUser where name=%s for update',(data['user'],))
        account=frappe.get_doc('User',data['user']);account.check_permission('read')
        if not account.enabled or account.user_type!='System User' or account.name in {'Guest','Administrator'}:frappe.throw('身份绑定必须选择有效的普通院内工作人员账号。')
        conflicts=frappe.get_all('Healthcare Practitioner',filters={'user_id':data['user'],'name':['!=',data['staff']]},pluck='name',limit_page_length=2)
        if conflicts:frappe.throw('此医院账号已绑定其他医务人员，须先核实原身份，不能覆盖。')
        staff=frappe.get_doc('Healthcare Practitioner',data['staff'],for_update=True);staff.check_permission('write')
        if str(staff.modified)!=str(data['expected_source_version']):frappe.throw('原身份来源版本已变化，请重新核对，不能覆盖。')
        if staff.user_id and staff.user_id!=data['user']:frappe.throw('原人员已有身份关联，请通过医院统一身份纠错流程保留旧映射后处理。')
        staff.user_id=data['user'];staff.save()
        return dict(doctype=staff.doctype,name=staff.name,user=data['user'])
    if kind=='qualification':
        if not record.reviewed_by or record.reviewed_by==record.created_by:frappe.throw('专业资质须有独立审核记录。')
        roles=set(frappe.get_roles(record.reviewed_by))
        if not (CLINICAL_ROLES&roles):frappe.throw('资质审核人的专业岗位已失效，请重新审核。')
        required(data,'company','department','staff','therapy_type','valid_from','valid_to','evidence_reference')
        user=staff_user(data['staff'])
        if 'Rehab Therapist' not in frappe.get_roles(user):frappe.throw('所选人员尚无康复治疗师岗位，登记资质不能自动授予岗位。')
        if get_datetime(data['valid_to'])<=now_datetime():frappe.throw('该资质已过期，不能作为未来排程能力生效。')
        return dict(credential_registered=True,staff=user,therapy_type=data['therapy_type'],reviewed_by=record.reviewed_by,notice='专业资质已登记。排程与执行须同时满足该资质有效期和原生班次；资质登记不代替排班。')
    if kind=='staff_change':
        if not actor['admin']:frappe.throw('仅人员管理岗位可执行停用。',frappe.PermissionError)
        user=staff_user(data['staff'])
        if user==actor['user'] or user=='Administrator':frappe.throw('不能通过此流程停用当前操作者或系统管理员。')
        if data.get('change_type')!='停用':frappe.throw('调岗涉及原生人事与任务交接，请先完成受控交接；不能直接改写历史岗位。')
        if frappe.db.exists('Rehab Treatment Task',{'assigned_to':user,'status':['in',['Scheduled','Accepted']],'ends_at':['>=',now_datetime()]}) or frappe.db.exists('Rehab Treatment Execution',{'actor':user,'status':'Running'}):frappe.throw('仍有未来或正在进行的治疗任务，请先完成改派、接收与当前治疗交接后再停用账号。')
        doc=native_doc('User',dict(enabled=0),user)
        frappe.clear_cache(user=user)
        return dict(doctype='User',name=doc.name,notice='账号已停用，历史执行与签名保留原人员。')
    if kind=='organization':
        if not actor['admin']:frappe.throw('仅组织管理岗位可维护组织。',frappe.PermissionError)
        target=data.get('target_doctype');required(data,'label')
        if data.get('target_name'):
            from rehab.admin_v11_commands import native
            native(target,data['target_name'],data.get('expected_source_version'),True)
        if target=='Medical Department':doc=native_doc(target,dict(department=data['label']),data.get('target_name'))
        elif target=='Rehab Therapy Team':
            required(data,'company','department','members')
            doc=native_doc(target,dict(team_name=data['label'],company=data['company'],department=data['department'],members=data['members'],enabled=1),data.get('target_name'))
        else:frappe.throw('院区与人事组织以医院原生主数据维护，此入口支持医疗科室和康复治疗组。')
        return dict(doctype=doc.doctype,name=doc.name)
    if kind=='role_profile':
        if not actor['admin']:frappe.throw('仅权限管理岗位可发布角色。',frappe.PermissionError)
        required(data,'role_name','matrix')
        role_name='Rehab Custom - '+data['role_name']
        if len(role_name)>140 or frappe.db.exists('Role',role_name):frappe.throw('角色名称过长或已存在；已有角色须保留历史并发布新版本。')
        rows=data['matrix']
        if not isinstance(rows,list) or not rows or len(rows)>500:frappe.throw('角色矩阵需包含1至500个业务对象。')
        for row in rows:
            if not isinstance(row,dict):frappe.throw('角色矩阵行格式无效。')
            for key in ('read','write','create','print','export','submit','cancel','delete','share','if_owner'):
                if key in row and type(row[key]) is not bool:frappe.throw('权限矩阵须通过明确勾选保存，不能使用字符串代替权限结论。')
            dt=row.get('doctype','')
            if not dt.startswith('Rehab ') or dt.startswith('Rehab Admin ') or not frappe.db.exists('DocType',dt):frappe.throw('自定义角色仅支持康复业务对象；系统管理与原生医院角色请按医院权限制度维护。')
            if any(row.get(key) for key in ('submit','cancel','delete','share')):frappe.throw('临床签署、删除与共享不能通过菜单角色自动授予。')
            for key in ('read','write','create','print','export'):
                if row.get(key) and not frappe.has_permission(dt,key):frappe.throw('不能发布超出本人可授予范围的权限。',frappe.PermissionError)
        role=native_doc('Role',dict(role_name=role_name,desk_access=1))
        from frappe.permissions import add_permission
        for row in rows:
            perm=add_permission(row['doctype'],role.name,permlevel=0)
            if not perm:
                perm=frappe.get_doc(dict(doctype='Custom DocPerm',parent=row['doctype'],parenttype='DocType',parentfield='permissions',role=role.name,permlevel=0,if_owner=1 if row.get('if_owner') else 0)).insert(ignore_permissions=True).name
            if perm:
                p=frappe.get_doc('Custom DocPerm',perm)
                for key in ('read','write','create','print','export','submit','cancel','delete','share'):
                    p.set(key,1 if row.get(key) and key in {'read','write','create','print','export'} else 0)
                p.if_owner=1 if row.get('if_owner') else 0
                p.save(ignore_permissions=True)
        frappe.clear_cache()
        permissions=frappe.get_all('Custom DocPerm',filters={'role':role.name},fields=['parent','if_owner','read','write','create','print','export','submit','cancel','delete','share'],order_by='parent asc, if_owner asc',limit_page_length=501)
        return dict(doctype='Role',name=role.name,permissions_digest=digest(permissions),notice='角色已发布，未自动分配给任何人员；患者范围仍受原生来源权限和康复业务守卫约束。')
    if kind in {'temporary_access','cover_access'}:
        from rehab.admin_grants import activate as activate_grant
        return activate_grant(record,data,staff_user(data['staff']))
    if kind=='export_permission':
        from rehab.admin_v11_commands import activate_output
        return activate_output(record,data,actor)
    if kind=='dictionary':
        if data.get('authority')!='Local':frappe.throw('权威系统字段只读，请从权威来源同步，不能本地覆盖。')
        dt=data['target_doctype']
        if dt in {'Diagnosis','Medical Department'}:
            required(data,'code','label')
            if frappe.db.exists(dt,data['code']):frappe.throw('原生字典编码已存在，不能覆盖原来源。')
            doc=frappe.get_doc({'doctype':dt,('diagnosis' if dt=='Diagnosis' else 'department'):data['label']})
            doc.insert(set_name=data['code'])
            return dict(doctype=dt,name=doc.name,source_version=str(doc.modified),clinical_source=True)
        if dt=='Rehab Acupoint':
            required(data,'company','code','label','entry_kind','source_reference','source_version')
            values=dict(company=data['company'],entry_kind=data['entry_kind'],standard_code=data['code'],entry_name=data['label'],
                source_reference=data['source_reference'],source_version=data['source_version'],enabled=0)
            for key in ('meridian','aliases','pinyin'):
                if data.get(key):values[key]=data[key]
            if data.get('location'):values['location']=data['location']
            meta=frappe.get_meta(dt)
            if 'location' in values and not meta.has_field('location'):frappe.throw('请先完成康复应用定位字段升级。')
            doc=native_doc(dt,values)
            return dict(doctype=dt,name=doc.name,source_version=str(doc.modified),pending_native_review=True,
                notice='词条已登记为未启用，须由实际临床审核人在来源核验界面核对并批准，不能将管理草稿批准当作专业验签。')
        if dt=='Therapy Type':
            required(data,'duration')
            if int(data['duration'])<=0:frappe.throw('治疗时长须大于0。')
            meta=frappe.get_meta(dt);values={}
            for key,value in [('therapy_type',data['label']),('default_duration',int(data['duration']))]:
                if meta.has_field(key):values[key]=value
            if not values:frappe.throw('当前治疗项目原生字段不兼容。')
            if frappe.db.exists(dt,data['code']):frappe.throw('编码已存在，请先查看原条目与引用，不能覆盖。')
            doc=frappe.new_doc(dt);doc.update(values);doc.name=data['code'];doc.insert(set_name=data['code'])
            return dict(doctype=dt,name=doc.name)
        if dt=='Rehab Resource':
            required(data,'company','department','resource_type')
            values=dict(resource_name=data['label'],company=data['company'],department=data['department'],resource_type=data['resource_type'],enabled=1)
            if data.get('native_service_unit'):values['native_service_unit']=data['native_service_unit']
            if data.get('capacity'):frappe.throw('容量以原生医疗服务单元为准，请先维护原生容量并核对未来预约；不得另存第二套容量。')
            doc=native_doc(dt,values)
            return dict(doctype=dt,name=doc.name)
        frappe.throw('经络穴位须通过院内专业来源核验后发布。请保留来源版本与材料，不得从未核验通用表单直接生成临床字典。')
    if kind=='dictionary_import':
        result=json.loads(record.result_json or '{}');preview=result.get('preview') or []
        good={r['row'] for r in preview if r.get('valid')}
        if not good:frappe.throw('没有通过校验的条目。')
        outcomes=[]
        for index,row in enumerate(data.get('rows') or [],1):
            if index not in good:
                outcomes.append(dict(row=index,status='Rejected',reason='未通过预览校验，保留原行。'));continue
            code=row['code'];label=row['label'];duration=row.get('duration')
            if not duration or not 5<=int(duration)<=720:frappe.throw('通过审核的治疗条目须逐行填写5至720分钟的有效时长。')
            if frappe.db.exists('Therapy Type',code):
                outcomes.append(dict(row=index,status='Conflict',code=code,reason='原编码已存在，未覆盖。'));continue
            doc=frappe.new_doc('Therapy Type');meta=frappe.get_meta('Therapy Type')
            for key,value in [('therapy_type',label),('default_duration',int(duration))]:
                if meta.has_field(key):doc.set(key,value)
            doc.insert(set_name=code)
            outcomes.append(dict(row=index,status='Created',code=code,name=doc.name))
        return dict(rows=outcomes,created=sum(r['status']=='Created' for r in outcomes),retained=sum(r['status']!='Created' for r in outcomes),notice='仅创建通过专业审核且当前无冲突的治疗条目；全部原行与冲突结果持续保留。')
    if kind=='code_mapping':
        if frappe.db.exists('Rehab Admin Record',{'kind':kind,'status':'Active','title':data['title'],'name':['!=',record.name]}):frappe.throw('此来源映射已存在生效版本，须先核对旧映射。')
        target=frappe.get_doc(data['target_doctype'],data['target_name']);target.check_permission('read')
        return dict(mapping_registered=True,business_sync_enabled=False,notice='已保存来源映射；正式收发仍由对应接口适配器验证，不自动同步临床事实。')
    if kind in {'connection','interface_mapping','protocol_test','migration'}:
        frappe.throw('正式接口或迁移执行器尚未接入。可保存配置、测试证据与核对计划，不能标记连接成功或执行生产切换。')
    if kind=='rule':
        cfg=data.get('configuration') or {}
        if data.get('domain')!='排程':frappe.throw('此业务域沿用已部署的专业审核接口和硬约束；本页保留变更、模拟及审核记录，不能用通用配置改写医嘱或临床筛查事实。')
        if not cfg.get('max_per_day') and not cfg.get('window_days'):frappe.throw('请明确填写可执行的排程次数或日期窗口约束。')
        return dict(runtime='rehab.admin_runtime.assert_schedule',constraints=cfg,notice='排程附加约束已生效；医嘱、签章、专业资质、原跨医嘱规则和资源冲突校验持续执行。')
    if kind=='release':
        frappe.throw('审核通过仅代表发布计划获批。实际部署须由发布工具核验双审批、窗口、备份与真实部署记录，页面不能伪造已上线状态。')
    if kind in {'backup_policy','restore_drill'}:
        if kind=='restore_drill':frappe.throw('恢复演练须由隔离恢复执行器提供实际结果；保存计划不代表已恢复。')
        return dict(configuration_only=True,backup_executed=False,notice='备份策略已生效登记，未执行即时备份或恢复。')
    if kind in {'incident','inspection','security_check','security_issue','knowledge','handover','export_request'}:
        return dict(workflow_only=True,notice='管理工作已启用；仅记录实际实施与证据，不自动执行外部命令或发送消息。')
    frappe.throw('当前业务没有可验证的生效适配器。')

def assign_role(record,user,actor):
    identifier(user,'工作人员编号')
    if not actor['admin'] or record.kind!='role_profile' or record.status!='Active':frappe.throw('当前岗位或版本不能分配角色。',frappe.PermissionError)
    activation=json.loads(record.result_json or '{}').get('activation') or {};role=activation.get('name')
    if not role or not role.startswith('Rehab Custom - '):frappe.throw('此版本没有对应已发布的康复角色。')
    permissions=frappe.get_all('Custom DocPerm',filters={'role':role},fields=['parent','if_owner','read','write','create','print','export','submit','cancel','delete','share'],order_by='parent asc, if_owner asc',limit_page_length=501)
    if digest(permissions)!=activation.get('permissions_digest'):frappe.throw('原生角色权限已变化，须重新核验发布版本后才能分配。')
    target=frappe.get_doc('User',user,for_update=True);target.check_permission('write')
    if not target.enabled or target.user_type!='System User':frappe.throw('仅可分配给已启用的院内工作人员账号。')
    already=role in {r.role for r in target.roles}
    if not already:target.append('roles',{'role':role});target.save()
    frappe.clear_cache(user=user)
    return dict(user=user,full_name=target.full_name,role=role,already_present=already,clinical_signing_granted=False,notice='岗位角色已分配；患者范围、敏感字段和临床签署仍按原有授权逐次核验。')

def revoke_role(record,actor):
    if not actor['admin']:frappe.throw('仅权限管理岗位可停用本应用发布的角色。',frappe.PermissionError)
    activation=json.loads(record.result_json or '{}').get('activation') or {};name=activation.get('name')
    if not name or not name.startswith('Rehab Custom - '):frappe.throw('此记录没有可停用的已发布角色。')
    role=frappe.get_doc('Role',name);role.check_permission('write')
    role.disabled=1;role.save()
    users=frappe.get_all('Has Role',filters={'role':name,'parenttype':'User'},pluck='parent')
    for user in users:frappe.clear_cache(user=user)
