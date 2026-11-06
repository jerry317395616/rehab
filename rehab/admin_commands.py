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

def reserve_local_code(record,doctype,code,label):
    """Keep local codes separate from native field-based identity, atomically."""
    if frappe.db.exists(doctype,label):frappe.throw('同名原生来源已存在，请关联原来源，不能重复创建或覆盖。')
    if not code:return
    from rehab.admin_policy import COMMAND,canonical,controlled
    identifier(code,'本地编码')
    legacy=frappe.db.sql("""select name from `tabRehab Admin Record`
        where company=%s and kind in ('organization','dictionary')
        and status in ('Active','Pending Verification') and name!=%s
        and json_unquote(json_extract(data_json,'$.target_doctype'))=%s
        and json_unquote(json_extract(data_json,'$.code'))=%s limit 1""",(record.company,record.name,doctype,code))
    if legacy or (code!=label and frappe.db.exists(doctype,code)):frappe.throw('本地编码已有来源或历史映射，请核对旧标识，不能重复使用。')
    key=digest(['admin-v11-native-code',record.company,doctype,code])
    if frappe.db.exists(COMMAND,key):frappe.throw('该机构的本地编码已关联原生来源，请保留原映射，不能重复使用。')
    with controlled():
        claim=frappe.get_doc(dict(doctype=COMMAND,name=key,actor=frappe.session.user,request_id='native-code:'+key[:32],request_digest=digest([record.name,doctype,code,label]),record=record.name,receipt_json=canonical(dict(record=record.name,company=record.company,doctype=doctype,local_code=code,native_name=label))))
        claim.__islocal=1;claim.insert(ignore_permissions=True,set_name=key)

def therapy_values(data):
    required(data,'label','duration','item_code','item_group')
    for key in ('item_code','item_group'):identifier(data[key],key)
    if type(data['duration']) is not int or not 5<=data['duration']<=720:frappe.throw('治疗时长须为5至720分钟的整数。')
    group=frappe.get_doc('Item Group',data['item_group']);group.check_permission('read')
    if frappe.db.exists('Item',data['item_code']):frappe.throw('原生服务项编码已存在，请选择其既有治疗项目维护，不能重复创建服务项。')
    return dict(therapy_type=data['label'],default_duration=data['duration'],item_code=data['item_code'],item_name=data['label'],item_group=group.name,is_billable=0)

def reserve_role_code(record,data):
    """A shared primary key serializes distinct submissions for the same code."""
    from rehab.admin_policy import COMMAND,canonical,controlled
    required(data,'role_code');code=data['role_code'].strip().upper();identifier(code,'角色编码')
    key=digest(['admin-v11-role-code',code])
    previous=frappe.get_all(COMMAND,filters={'record':record.name,'request_id':['like','role-code:%']},fields=['name','receipt_json'],limit_page_length=2)
    if previous and (len(previous)!=1 or previous[0].name!=key):frappe.throw('已提交的角色编码须保留历史，不能在原申请中换码；请新建角色申请。')
    existing=frappe.db.get_value(COMMAND,key,'record')
    if existing:
        if existing!=record.name:frappe.throw('角色编码已由另一申请占用，请核对原角色，不能重复使用。')
        return code
    old=frappe.db.sql("""select name from `tabRehab Admin Record` where kind='role_profile'
        and name!=%s and status not in ('Draft','Returned')
        and upper(json_unquote(json_extract(data_json,'$.role_code')))=%s limit 1""",(record.name,code))
    if old:frappe.throw('角色编码已有已提交的历史版本，不能重复使用。')
    with controlled():
        claim=frappe.get_doc(dict(doctype=COMMAND,name=key,actor=frappe.session.user,request_id='role-code:'+key[:32],request_digest=digest([record.name,code]),record=record.name,receipt_json=canonical(dict(record=record.name,role_code=code))))
        claim.__islocal=1
        try:claim.insert(ignore_permissions=True,set_name=key)
        except frappe.DuplicateEntryError:frappe.throw('角色编码已由另一并发申请占用，请刷新核对。')
    return code

def create_nonbillable_therapy(values):
    # Healthcare's after_insert unconditionally adds a zero-price Item Price.
    # Remove only that new transaction-owned placeholder, before committing.
    if frappe.db.exists('Item',values['item_code']):frappe.throw('服务项已存在，不能覆盖。')
    doc=frappe.new_doc('Therapy Type');doc.update(values);doc.insert()
    prices=frappe.get_all('Item Price',filters={'item_code':doc.item},fields=['name','creation','price_list_rate'])
    for price in prices:
        if float(price.price_list_rate or 0)!=0 or get_datetime(price.creation)<get_datetime(doc.creation):frappe.throw('检测到并非本次新建的占位价格，已停止创建以保留原价格。')
        # Internal rollback of our own just-created placeholder only. Do not
        # grant technical staff a general Item Price delete permission.
        frappe.delete_doc('Item Price',price.name,ignore_permissions=True)
    return doc,len(prices)

def activate(record,data,actor):
    kind=record.kind
    from rehab.admin_v11_commands import activate_source_change,activate_staff_change
    changed=activate_source_change(record,data,actor)
    if changed is not None:return changed
    if kind=='staff_change':
        changed=activate_staff_change(record,data,actor)
        if changed is not None:return changed
    if kind=='onboarding':
        from rehab.admin_v11_people import onboard
        return onboard(record,data,actor)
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
        from rehab.admin_v11_commands import assert_staff_change_ready
        assert_staff_change_ready(record,data,actor)
        user=staff_user(data['staff'])
        if user==actor['user'] or user=='Administrator':frappe.throw('不能通过此流程停用当前操作者或系统管理员。')
        if data.get('change_type')!='停用':frappe.throw('调岗涉及原生人事与任务交接，请先完成受控交接；不能直接改写历史岗位。')
        if frappe.db.exists('Rehab Treatment Task',{'assigned_to':user,'status':['in',['Scheduled','Accepted']],'ends_at':['>=',now_datetime()]}) or frappe.db.exists('Rehab Treatment Execution',{'actor':user,'status':'Running'}):frappe.throw('仍有未来或正在进行的治疗任务，请先完成改派、接收与当前治疗交接后再停用账号。')
        doc=native_doc('User',dict(enabled=0),user)
        frappe.clear_cache(user=user)
        from rehab.admin_v11_commands import staff_change_applied
        staff_change_applied(record,actor)
        return dict(doctype='User',name=doc.name,notice='账号已停用，历史执行与签名保留原人员。')
    if kind=='organization':
        if not actor['admin']:frappe.throw('仅组织管理岗位可维护组织。',frappe.PermissionError)
        target=data.get('target_doctype');required(data,'label')
        if data.get('target_name'):frappe.throw('已有来源必须使用带来源版本的修改操作，不能按新建覆盖。')
        reserve_local_code(record,target,data.get('code'),data['label'])
        if target=='Medical Department':doc=native_doc(target,dict(department=data['label']),data.get('target_name'))
        elif target=='Rehab Therapy Team':
            required(data,'company','department','members')
            doc=native_doc(target,dict(team_name=data['label'],company=data['company'],department=data['department'],members=data['members'],enabled=1),data.get('target_name'))
        else:frappe.throw('院区与人事组织以医院原生主数据维护，此入口支持医疗科室和康复治疗组。')
        return dict(doctype=doc.doctype,name=doc.name,local_code=data.get('code'),native_label=data['label'])
    if kind=='role_profile':
        if not actor['admin']:frappe.throw('仅权限管理岗位可发布角色。',frappe.PermissionError)
        from rehab.admin_policy import validate_role_boundaries
        validate_role_boundaries(data)
        required(data,'role_name','role_code','matrix')
        role_code=reserve_role_code(record,data)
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
            meta=frappe.get_meta(dt)
            if not meta.permissions:frappe.throw('该来源采用独立业务接口授权，不能添加通用文档权限。')
            level=row.get('permlevel',0)
            if type(level) is not int or level not in {0,*[int(field.permlevel or 0) for field in meta.fields]}:frappe.throw('字段权限级不存在，不能登记未生效的字段范围。')
            if level:
                if any(row.get(key) for key in ('create','print','export','submit','cancel','delete','share','if_owner')):frappe.throw('高层字段权限仅支持读取和写入；不按本人范围伪装字段限制。')
                if not any(other.get('doctype')==dt and other.get('permlevel',0)==0 and other.get('read') for other in rows):frappe.throw('字段层级须同时定义本版本的0级文档读取入口。')
                for key in ('read','write'):
                    if row.get(key) and actor['user']!='Administrator' and level not in meta.get_permlevel_access(permission_type=key,user=actor['user']):frappe.throw('不能发布超过本人实际字段层级的权限。',frappe.PermissionError)
            if any(row.get(key) for key in ('submit','cancel','delete','share')):frappe.throw('临床签署、删除与共享不能通过菜单角色自动授予。')
            for key in ('read','write','create','print','export'):
                if row.get(key) and not frappe.has_permission(dt,key):frappe.throw('不能发布超出本人可授予范围的权限。',frappe.PermissionError)
        role=native_doc('Role',dict(role_name=role_name,desk_access=1))
        from frappe.permissions import setup_custom_perms
        from frappe.core.doctype.doctype.doctype import validate_permissions_for_doctype
        for dt in sorted({row['doctype'] for row in rows}):setup_custom_perms(dt)
        for row in rows:
            perm=frappe.get_doc(dict(doctype='Custom DocPerm',parent=row['doctype'],parenttype='DocType',parentfield='permissions',role=role.name,permlevel=row.get('permlevel',0),if_owner=1 if row.get('if_owner') else 0)).insert(ignore_permissions=True).name
            if perm:
                p=frappe.get_doc('Custom DocPerm',perm)
                for key in ('read','write','create','print','export','submit','cancel','delete','share'):
                    p.set(key,1 if row.get(key) and key in {'read','write','create','print','export'} else 0)
                p.if_owner=1 if row.get('if_owner') else 0
                p.save(ignore_permissions=True)
        for dt in sorted({row['doctype'] for row in rows}):validate_permissions_for_doctype(dt)
        frappe.clear_cache()
        permissions=frappe.get_all('Custom DocPerm',filters={'role':role.name},fields=['parent','permlevel','if_owner','read','write','create','print','export','submit','cancel','delete','share'],order_by='parent asc, permlevel asc, if_owner asc',limit_page_length=501)
        return dict(doctype='Role',name=role.name,role_code=role_code,permissions_digest=digest(permissions),permissions_schema=2,scope_mode='existing_native',custom_scope_applied=False,custom_masking_applied=False,notice='已发布原生文档与字段层级矩阵，未自动分配人员。不修改全局字段层级；同层字段统一受控，自由文本范围及任意同层脱敏不生效。原有患者与输出守卫继续核验。')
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
            reserve_local_code(record,dt,data['code'],data['label'])
            doc=frappe.get_doc({'doctype':dt,('diagnosis' if dt=='Diagnosis' else 'department'):data['label']})
            doc.insert()
            return dict(doctype=dt,name=doc.name,local_code=data['code'],native_label=data['label'],source_version=str(doc.modified),clinical_source=True)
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
            values=therapy_values(data)
            reserve_local_code(record,dt,data['code'],data['label'])
            doc,removed=create_nonbillable_therapy(values)
            return dict(doctype=dt,name=doc.name,local_code=data['code'],native_label=data['label'],item_code=doc.item_code,item=doc.item,is_billable=False,charge_mapping_created=False,removed_new_price_placeholders=removed)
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
            from rehab.admin_policy import COMMAND
            claim=digest(['admin-v11-native-code',record.company,'Therapy Type',code])
            if frappe.db.exists('Therapy Type',label) or frappe.db.exists(COMMAND,claim):
                outcomes.append(dict(row=index,status='Conflict',code=code,reason='原名称或本地编码已存在，未覆盖。'));continue
            reserve_local_code(record,'Therapy Type',code,label)
            values=therapy_values({**row,'item_group':row.get('item_group') or data.get('item_group')})
            doc,removed=create_nonbillable_therapy(values)
            outcomes.append(dict(row=index,status='Created',code=code,name=doc.name,item_code=doc.item_code,item=doc.item,is_billable=False,removed_new_price_placeholders=removed))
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

def assign_role(record,user,actor,*,grant=None):
    identifier(user,'工作人员编号')
    if not actor['admin'] or record.kind!='role_profile' or record.status!='Active':frappe.throw('当前岗位或版本不能分配角色。',frappe.PermissionError)
    activation=json.loads(record.result_json or '{}').get('activation') or {};role=activation.get('name')
    from rehab.admin_policy import validate_role_boundaries
    validate_role_boundaries(json.loads(record.data_json or '{}'))
    if not role or not role.startswith('Rehab Custom - '):frappe.throw('此版本没有对应已发布的康复角色。')
    published=frappe.get_doc('Role',role,for_update=True);published.check_permission('read')
    if published.disabled:frappe.throw('原生角色已停用，不能继续分配；请重新核验有效发布版本。')
    fields=['parent','if_owner','read','write','create','print','export','submit','cancel','delete','share'];order='parent asc, if_owner asc'
    if activation.get('permissions_schema')==2:fields.insert(1,'permlevel');order='parent asc, permlevel asc, if_owner asc'
    elif frappe.db.exists('Custom DocPerm',{'role':role,'permlevel':['!=',0]}):frappe.throw('旧发布版本只包含0级文档权限；字段层级已变化，请发布新版本后重新核验。')
    permissions=frappe.get_all('Custom DocPerm',filters={'role':role},fields=fields,order_by=order,limit_page_length=501)
    if digest(permissions)!=activation.get('permissions_digest'):frappe.throw('原生角色权限已变化，须重新核验发布版本后才能分配。')
    # Approval and an unchanged published digest do not preserve a distributor's
    # authority. Recheck today's native actions and field levels on every grant.
    for permission in permissions:
        dt=permission['parent'];level=int(permission.get('permlevel') or 0)
        for action in ('read','write','create','print','export','submit','cancel','delete','share'):
            if not permission.get(action):continue
            if action in {'submit','cancel','delete','share'} or not frappe.has_permission(dt,action,user=actor['user']):frappe.throw('当前分配人没有此角色所包含的全部可授予动作权限。',frappe.PermissionError)
            if level and (action not in {'read','write'} or actor['user']!='Administrator' and level not in frappe.get_meta(dt).get_permlevel_access(permission_type=action,user=actor['user'])):frappe.throw('当前分配人的实际字段层级不足，不能转授此已发布角色。',frappe.PermissionError)
    target=frappe.get_doc('User',user,for_update=True);target.check_permission('write')
    if not target.enabled or target.user_type!='System User':frappe.throw('仅可分配给已启用的院内工作人员账号。')
    already=role in {r.role for r in target.roles}
    if not already:
        if grant:grant(target,role)
        else:target.append('roles',{'role':role});target.save()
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
