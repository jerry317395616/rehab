"""V11 rule publication and source-bound integration evidence.

All clinical writes go through their existing professional services. A transport
log or saved endpoint is never treated as a verified clinical business receipt.
"""
from rehab.function_access import business_functions
import json
import uuid
import frappe
from frappe.utils import now_datetime, get_datetime
from rehab.admin_v11_integration_rules import configuration, simulate, mapping_preview, migration_preview, digest


def parsed(value):
    return json.loads(value or '{}') if isinstance(value,(str,type(None))) else value


def checked(function,*args):
    try:return function(*args)
    except (ValueError,TypeError,KeyError) as error:frappe.throw(str(error))


def store(doc,**values):
    doc.result_json=frappe.as_json({**parsed(doc.result_json),**values})


def not_configured(system=None):
    from rehab.integrations import integration_status
    status=integration_status()
    return dict(status='NotConfigured',provider_status='NotConfigured',system=system,
        external_request_sent=False,business_verified=False,signature_verified=False,
        provider_request=None,notice='尚无可验证的正式厂商适配器；未发送外部请求，原业务状态和既有请求保持不变。',
        providers=status)


def rule_content(data):
    cfg=checked(configuration,data)
    if data.get('domain')=='筛查':
        if not cfg.get('screening_content'):frappe.throw('请填写完整的临床筛查来源、条件及复审信息。')
        from rehab.screening_rules import normalize
        return checked(normalize,cfg['screening_content'])
    return cfg


def screening_bridge(doc,action,data,extra):
    """No set_user, no direct writes to protected native screening records."""
    from rehab import screening_api as S
    content=rule_content(data);binding=parsed(doc.result_json).get('native_rule') or {}
    current=S.get_rule(binding['name']) if binding else None
    if current:
        native=current['rule']
        if native['company']!=doc.company:frappe.throw('筛查来源机构与管理版本不一致。')
        if str(native['modified'])!=binding.get('modified'):frappe.throw('原生筛查规则已由其他流程更新，请重新核对来源，不能覆盖旧版本。')
    if action=='submit':
        if not current:
            copy_from=None
            if data.get('source_record'):
                source=frappe.get_doc('Rehab Admin Record',data['source_record'])
                from rehab.admin_api import project
                project(source)
                if source.kind!='rule' or source.company!=doc.company:frappe.throw('新版本必须继承同机构的规则系列。')
                copy_from=parsed(source.result_json).get('native_rule',{}).get('name')
            request=str(uuid.uuid5(uuid.NAMESPACE_URL,'rehab-admin-screening:'+doc.name))
            current=S.create_rule(doc.company,content,request,copy_from=copy_from)
        elif digest(current['content'])!=digest(content):
            current=S.update_rule(binding['name'],binding['modified'],content)
        current=S.change_rule(current['rule']['name'],str(current['rule']['modified']),'submit',
            extra.get('reason') or '提交本版院内专业筛查审核。',assigned_reviewer=data.get('reviewer'))
    elif action in {'approve','return','revoke'}:
        if not current or digest(current['content'])!=digest(content):frappe.throw('管理版本与原生筛查内容未对应，不能审核或撤回。')
        operation={'approve':'publish','return':'return','revoke':'withdraw'}[action]
        current=S.change_rule(binding['name'],binding['modified'],operation,extra.get('reason'),
            confirmed=extra.get('confirmed') is True)
    else:return
    native=current['rule']
    store(doc,native_rule=dict(name=native['name'],modified=str(native['modified']),
        content_digest=digest(current['content']),status=native['status'],version=native['version']))


def editable(doc,a):
    from rehab.admin_api import creatable
    if doc.status not in {'Draft','Returned'} or doc.kind not in creatable(a):frappe.throw('仅当前有权维护的草稿可以执行此校验。',frappe.PermissionError)


def handle(doc,action,data,extra,a):
    if doc.kind=='rule':
        if action in {'submit','approve','activate','simulate'}:rule_content(data)
        if data.get('domain')=='筛查' and action in {'submit','approve','return','revoke'}:
            # Root applies its independent reviewer/state checks in this same transaction.
            screening_bridge(doc,action,data,extra)
        return None
    if action=='test_mapping':
        if doc.kind not in {'interface_mapping','protocol_test'}:frappe.throw('请选择字段映射或协议联调草稿。')
        editable(doc,a)
        rows=checked(mapping_preview,data.get('mapping'),data.get('test_cases'))
        return dict(result=dict(mapping_test=dict(at=str(now_datetime()),actor=a['user'],digest=digest(data),
            rows=rows,passed=all(row['passed'] for row in rows),validation_only=True,external_request_sent=False),
            preview=rows,protocol_tests=rows))
    if action=='run_migration':
        if doc.kind!='migration':frappe.throw('请选择历史迁移核对计划。')
        editable(doc,a)
        if str(data.get('isolated_target') or '').strip() in {getattr(frappe.local,'site',''),frappe.utils.get_url()}:frappe.throw('隔离核对目标不能是当前生产站点。')
        rows=checked(migration_preview,data)
        result=dict(at=str(now_datetime()),actor=a['user'],digest=digest(data),rows=rows,
            index_passed=all(row['passed'] for row in rows),production_write=False,isolated_import_executed=False,
            attachment_content_verified=False,original_signature_verified=False,provider_status='NotConfigured',
            notice='已执行来源索引与分层关系核对；尚未执行数据库迁移、附件内容比对或原签名验证。')
        return dict(result=dict(migration_validation=result,preview=rows,checks=rows))
    if action=='verify_migration':
        if doc.kind!='migration':frappe.throw('请选择历史迁移核对计划。')
        result=parsed(doc.result_json).get('migration_validation') or {}
        if result.get('digest')!=digest(data) or not result.get('index_passed'):frappe.throw('当前来源索引校验未全部通过，须修正后重新运行。')
        if a['user'] in {doc.created_by,doc.last_edited_by,result.get('actor')}:frappe.throw('迁移核验须由独立复核人执行。',frappe.PermissionError)
        frappe.throw('正式迁移执行器与原附件、签名核验适配尚未接入；索引核对通过不代表迁移已完成，不能确认生产切换。')
    if action in {'query_receipt','retry'}:
        source=extra.get('source');name=extra.get('source_name');version=extra.get('source_version')
        if not source or not name or not version:frappe.throw('须先选择原业务对象和准确版本；不能以接口配置记录代替原业务请求。')
        result=native_command(source,name,version,action,extra,a)
        return dict(result=dict(last_original_request=result))
    if action=='submit' and doc.kind=='interface_mapping':
        result=parsed(doc.result_json).get('mapping_test') or {}
        if result.get('digest')!=digest(data) or not result.get('passed'):frappe.throw('请完成当前协议版本的全部映射样例，再提交复核。')
    if action=='submit' and doc.kind=='protocol_test':
        from rehab.admin_evidence import has_pdf
        rows=data.get('test_results')
        if not isinstance(rows,list) or not rows or any(not isinstance(row,dict) or type(row.get('passed')) is not bool or not row.get('evidence') for row in rows):frappe.throw('请逐项登记实际联调结论及对应证据，不得把计划清单当作验证结果。')
        if not all(row['passed'] for row in rows) or not has_pdf(doc):frappe.throw('存在未通过场景或缺少可读取正式联调报告，不能提交发布审核。')
    return None


def activate(doc,data,a):
    if doc.kind!='rule':
        if doc.kind=='interface_mapping':
            result=parsed(doc.result_json).get('mapping_test') or {}
            if result.get('digest')!=digest(data) or not result.get('passed'):frappe.throw('当前协议映射样例未通过，不能发布。')
            return dict(configuration_registered=True,adapter_enabled=False,**not_configured(data.get('system')))
        frappe.throw('正式厂商或迁移执行器尚未接入，已审核配置可继续保留，不能标记连接成功或已切换。')
    cfg=rule_content(data)
    if not doc.reviewed_by or doc.reviewed_by in {doc.created_by,doc.last_edited_by}:frappe.throw('须保留独立专业审核结论后方可生效。')
    from rehab.admin_policy import CLINICAL_ROLES
    if not frappe.db.get_value('User',doc.reviewed_by,'enabled') or not (CLINICAL_ROLES&set(business_functions(doc.reviewed_by))):frappe.throw('原专业审核人的有效岗位已变化，请重新进行独立专业审核。')
    if doc.valid_to and get_datetime(doc.valid_to)<=now_datetime():frappe.throw('当前专业规则已过有效期，请建立新版本。')
    domain=data['domain']
    if domain=='筛查':
        binding=parsed(doc.result_json).get('native_rule') or {}
        if not binding:frappe.throw('缺少对应的原生临床筛查版本。')
        from rehab.screening_api import get_rule
        current=get_rule(binding['name']);native=current['rule']
        if str(native['modified'])!=binding.get('modified') or digest(current['content'])!=binding.get('content_digest') or native['status'] not in {'Published','Scheduled'}:frappe.throw('原生筛查版本尚未审核生效或已变化。')
        return dict(doctype='Rehab Screening Rule',name=native['name'],source_version=str(native['modified']),
            native_status=native['status'],scheduled=native['status']=='Scheduled',notice='依据原生规则的专业审批与有效期执行筛查；不覆盖既往筛查结果。')
    supersession=checked_supersession(doc,data)
    if domain=='医嘱':return dict(runtime='rehab.eligibility.assert_authorized_order',constraints=cfg,clinical_gate_preserved=True,supersession=supersession,
        provider_status='NotConfigured',notice='独立审核的门禁配置已登记；CA未接入时仍阻断治疗与计费，配置发布不代表医嘱已签署。')
    if domain=='排程':return dict(runtime='rehab.admin_runtime.assert_schedule',defaults_runtime='rehab.admin_runtime.schedule_defaults',constraints=cfg,supersession=supersession,
        notice='每日次数上限与原生硬约束共同核验；默认展示天数和条数仅影响入口，不限制实际可选日期。')
    return dict(runtime='rehab.admin_runtime.message_channel_allowed',constraints=cfg,in_app_preserved=True,supersession=supersession,
        notice='对新预警的原生外部通知队列执行渠道范围；沿用原接收人、同意记录和业务键。配置不代表已发送、送达或本人已读。')


def checked_supersession(doc,data):
    """A server-owned chain replaces a source version without editing its history."""
    if not data.get('source_record'):return None
    from rehab.admin_api import project
    source=frappe.get_doc('Rehab Admin Record',data['source_record'],for_update=True)
    project(source);original=parsed(source.data_json)
    if source.name==doc.name or source.kind!='rule' or source.company!=doc.company or (source.department or '')!=(doc.department or '') or original.get('domain')!=data.get('domain'):
        frappe.throw('替代版本须属于同一规则业务域、机构与科室范围。')
    if not data.get('source_version') or str(source.modified)!=str(data['source_version']):frappe.throw('被替代规则的来源版本已变化，请重新读取后建立新版本。')
    if source.status not in {'Active','Revoked'} or not parsed(source.result_json).get('activation'):frappe.throw('替代链必须引用实际发布过的规则版本；草稿请继续编辑。')
    effective=get_datetime(doc.valid_from or now_datetime())
    if source.valid_from and get_datetime(source.valid_from)>effective:frappe.throw('后继版本不能早于其原版本的已审核生效时间。')
    prior_link=parsed(source.result_json).get('activation',{}).get('supersession') or {}
    if source.status=='Revoked' and prior_link.get('effective_from') and get_datetime(source.modified)<get_datetime(prior_link['effective_from']):frappe.throw('该待生效版本已提前撤回，请从实际现行版本创建变更。')
    # A current read under the source row lock prevents concurrent sibling activations.
    successors=frappe.db.sql('''select name,status,modified,result_json from `tabRehab Admin Record`
        where kind='rule' and status in ('Active','Revoked') and name!=%s
        and JSON_UNQUOTE(JSON_EXTRACT(result_json,'$.activation.supersession.source_record'))=%s
        limit 501 for update''',(doc.name,source.name),as_dict=True)
    if len(successors)>500:frappe.throw('规则后继版本超过核对上限。')
    for successor in successors:
        link=parsed(successor.result_json).get('activation',{}).get('supersession') or {}
        if successor.status=='Revoked' and link.get('effective_from') and get_datetime(successor.modified)<get_datetime(link['effective_from']):continue
        frappe.throw('此规则版本已有实际发布的后继版本，请从现行版本创建变更，不能并发发布两个分支。')
    return dict(source_record=source.name,expected_source_version=str(source.modified),domain=data['domain'],
        company=doc.company,department=doc.department or '',effective_from=str(doc.valid_from or now_datetime()),
        reviewed_by=doc.reviewed_by,reviewed_at=str(doc.reviewed_at),activated_by=frappe.session.user,
        notice='原版本及事件完全保留；自新版本生效时间起不再叠加原规则，停止新版不自动恢复旧规则。')


def rule_runtime_state(doc,at=None):
    """Read-only display of supersession; never rewrite the historic workflow state."""
    data=parsed(doc.data_json)
    if doc.kind!='rule' or data.get('domain')=='筛查':return {}
    at=get_datetime(at or now_datetime())
    rows=frappe.db.sql('''select name,status,modified,result_json from `tabRehab Admin Record`
        where kind='rule' and company=%s and coalesce(department,'')=%s
        and status in ('Active','Revoked')
        and JSON_UNQUOTE(JSON_EXTRACT(result_json,'$.activation.supersession.source_record'))=%s
        order by modified desc limit 501''',(doc.company,doc.department or '',doc.name),as_dict=True)
    if len(rows)>500:frappe.throw('规则后继版本超过核对上限。')
    for row in rows:
        link=parsed(row.result_json).get('activation',{}).get('supersession') or {}
        if link.get('domain')!=data.get('domain') or not link.get('effective_from'):continue
        when=get_datetime(link['effective_from'])
        if when>at or row.status=='Revoked' and get_datetime(row.modified)<when:continue
        return dict(runtime_status='已替代',superseded_by=row.name,superseded_at=str(when),runtime_active=False)
    if doc.status!='Active':return dict(runtime_status=doc.status,runtime_active=False)
    if doc.valid_from and get_datetime(doc.valid_from)>at:return dict(runtime_status='待生效',runtime_active=False)
    if doc.valid_to and get_datetime(doc.valid_to)<at:return dict(runtime_status='已到期',runtime_active=False)
    return dict(runtime_status='生效中',runtime_active=True)


NATIVE={
    'integration_logs':'Integration Request','clinical_operations':'Rehab Clinical Workspace Operation',
    'patient_operations':'Rehab Patient Operation','alert_deliveries':'Rehab Alert Delivery',
    'clinical_records':'Rehab Clinical Workspace','orders':'Rehab Order',
}


def read_native(source,name,expected_version=None):
    if source not in NATIVE:frappe.throw('当前原业务来源未接入受控查询。',frappe.PermissionError)
    if source=='clinical_records':
        from rehab.clinical_v8_store import read
        doc=read(name)
    elif source in {'clinical_operations','patient_operations'}:
        doc=frappe.get_doc(NATIVE[source],name)
        if doc.actor!=frappe.session.user:frappe.throw('仅原操作者可以调阅本人原始请求。',frappe.PermissionError)
        if source=='clinical_operations':
            from rehab.clinical_v8_store import access,verify_refs
            access();verify_refs(parsed(doc.refs_json))
        else:
            from rehab.patient_v7_api import guard,verify_refs
            guard('05');verify_refs(parsed(doc.refs_json))
    elif source=='alert_deliveries':
        from rehab.alert_delivery_api import access
        from rehab.alert_sources import visible
        from rehab.assessment_api import _visible_link
        from rehab.permissions import is_manager
        access();doc=frappe.get_doc(NATIVE[source],name)
        if doc.recipient!=frappe.session.user and not is_manager():frappe.throw('只能读取本人通知或有权管理的机构通知。',frappe.PermissionError)
        alert=frappe.get_doc('Rehab Alert',doc.alert)
        if not _visible_link('Company',doc.company) or not visible(alert.kind,alert.source_name,frappe.session.user,alert):frappe.throw('当前账号不能调阅原通知业务来源。',frappe.PermissionError)
    else:
        doc=frappe.get_doc(NATIVE[source],name);doc.check_permission('read')
    if expected_version and str(doc.modified)!=str(expected_version):frappe.throw('原业务版本已改变，请重新载入；旧请求不能应用到新文书。')
    return doc


def source_scope(doc):
    if doc.doctype in {'Rehab Clinical Workspace Operation','Rehab Patient Operation'}:
        key=doc.get('encounter_key') or doc.get('encounter')
        if doc.get('patient') and key:
            from rehab.referral_api import visit
            source=visit(doc.patient,key)
            return source.company,source.get('medical_department') or source.get('department')
        # Non-patient operations expose no institution claim; scoped views omit them.
        return None,None
    if doc.doctype=='Rehab Alert Delivery':
        alert=frappe.get_doc('Rehab Alert',doc.alert)
        return alert.company,alert.get('department')
    if doc.doctype=='Rehab Clinical Workspace' and doc.patient and doc.encounter_key:
        from rehab.referral_api import visit
        source=visit(doc.patient,doc.encounter_key)
        return source.company,source.get('medical_department') or source.get('department')
    return doc.get('company'),doc.get('department') or doc.get('clinical_department')


def native_projection(source,doc):
    from rehab.admin_sources import SOURCES,available_fields,display_users
    keys=[key for key,_ in available_fields(doc.doctype,SOURCES[source][1])]+['name','modified','creation']
    result={key:doc.get(key) for key in keys};result['_source']=doc.doctype
    result['source_version']=str(doc.modified)
    result['source_name']=doc.name
    result['business_type']=doc.get('kind') or doc.get('action') or doc.doctype
    result['business_status']=doc.get('status') or '已登记原请求，须核验原回执'
    if source=='alert_deliveries':result['technical_status']=doc.get('status');result['business_status']='消息回执不等同于原业务已完成'
    company,department=source_scope(doc)
    if company:result['company']=company
    if department:result['department']=department
    display_users(result)
    return result


def native_listing(source,search='',page=1,page_size=20,company=None,department=None,status=None):
    """Bounded candidates, individually authorized through original private APIs."""
    from rehab.admin_sources import SOURCES,available_fields
    dt=NATIVE[source];filters={};meta=frappe.get_meta(dt)
    if source in {'clinical_operations','patient_operations'}:filters['actor']=frappe.session.user
    if company and meta.has_field('company'):filters['company']=company
    if department and meta.has_field('department'):filters['department']=department
    if status and meta.has_field('status'):filters['status']=status
    if search:filters['name']=['like','%'+str(search)[:100]+'%']
    candidates=frappe.get_all(dt,filters=filters,pluck='name',order_by='modified desc,name asc',limit_page_length=501)
    rows=[]
    for name in candidates[:500]:
        try:doc=read_native(source,name)
        except frappe.PermissionError:continue
        actual_company,actual_department=source_scope(doc)
        if company and actual_company!=company or department and actual_department!=department:continue
        rows.append(native_projection(source,doc))
    return dict(rows=rows[(page-1)*page_size:page*page_size],total=len(rows),
        columns=[dict(key=k,title=v) for k,v in available_fields(dt,SOURCES[source][1])],sources=[dt],
        notice='仅展示逐项核验原业务权限的前500个来源，请按编号检索缩小范围。' if len(candidates)>500 else '仅展示当前账号可核对的原业务来源；不包含患者姓名及原始报文。')


def native_command(source,name,expected_version,action,extra,a=None):
    doc=read_native(source,name,expected_version)
    if action not in {'query_receipt','retry'}:frappe.throw('原请求处理动作无效。')
    if source in {'clinical_operations','patient_operations'}:
        if doc.actor!=frappe.session.user:frappe.throw('原请求回执须由原操作者本人查询，系统管理授权不代替临床来源授权。',frappe.PermissionError)
        if extra.get('original_request_id')!=doc.request_id:frappe.throw('原请求号不匹配，已清除跨对象处理上下文。')
        if action=='retry':frappe.throw('此请求已有院内不可变回执，不能重建或重复办理；请查询原请求结果。')
        if source=='clinical_operations':
            from rehab.clinical_v8_api import receipt_for
            result=receipt_for(doc)
        else:
            from rehab.patient_v7_api import operation_receipt
            result=operation_receipt(doc)
        return dict(source=source,name=doc.name,version=str(doc.modified),request_id=doc.request_id,original_receipt=result,external_request_sent=False)
    if action=='retry':
        if source=='integration_logs':frappe.throw('技术日志的失败或超时不证明业务明确失败；须通过已核实厂商适配器按原请求查询，不能直接补发。')
        if source=='alert_deliveries':frappe.throw('通知补偿须由原渠道执行器按原消息业务键处理；本入口不重建通知或原业务任务。')
    return dict(source=source,name=doc.name,version=str(doc.modified),technical_status=doc.get('status'),**not_configured())


def facts(value):
    return [dict(field=key,value=item) for key,item in value.items() if not isinstance(item,(list,dict))]


def datasets(doc):
    data=parsed(doc.data_json);result=parsed(doc.result_json);out={}
    if doc.kind=='rule':
        domain=data.get('domain');cfg=data.get('configuration') or {}
        out['preview']=[dict(row,name=row.get('name'),value=row.get('actual'),result='通过' if row.get('passed') else '未通过') for row in result.get('rows') or []]
        binding=result.get('native_rule') or {}
        items=[]
        def condition(name,expected,actual,evidence,severity='硬约束',exception_allowed=False):
            items.append(dict(name=name,requirement=expected,expected=expected,actual=actual,result=actual,
                value=actual,evidence=evidence,severity=severity,exception_allowed=exception_allowed,
                strategy='新版本审批后生效；历史记录持续保留'))
        if domain=='医嘱':
            condition('临床确认','实际主管临床医师确认','必须保留','原生医嘱专业审核门禁')
            condition('CA验签','正式厂商有效验签','NotConfigured','rehab.integrations 尚未接入正式CA；治疗与计费继续阻断')
        elif domain=='筛查':
            content=cfg.get('screening_content') or {}
            for key,label in [('diagnoses','诊断条件'),('excluded_diagnoses','排除诊断'),('care_setting','就诊类型'),('age_min','最低年龄'),('age_max','最高年龄'),('admission_hours_max','入院时窗'),('vital_max_age_hours','体征有效时长'),('review_due_on','临床复审截止')]:
                if key in content:
                    value=content[key];value='、'.join(value) if isinstance(value,list) else value
                    condition(label,value if value is not None else '未设限制',binding.get('status') or '草稿未发布','筛查条件来自本版本配置；实际患者由原生筛查服务核验')
            if binding:condition('原生规则版本',binding['name'],binding.get('status'),str(binding.get('version'))+' / '+binding.get('modified',''))
        elif domain=='消息':
            condition('触发事件','原康复预警事件',cfg.get('event_type') or '未配置','保持原事件与业务任务不变')
            condition('接收人','原业务接收人',cfg.get('recipient_mode') or '未配置','沿用当前来源权限、本人同意与渠道绑定')
            condition('去重','同一业务键只建立一次',cfg.get('deduplicate'),'原生预警及通知delivery_key去重')
            condition('渠道','保留站内待办','、'.join(cfg.get('channels') or []),'外部渠道另核验配置；不据此认定已送达或已读')
        elif domain=='排程':
            condition('治疗项目状态','项目启用','保存时实时核验','停用项目不得新建排程')
            condition('专业资质与容量','必须通过','保留原生门禁','签章、班次、项目资质、容量逐笔核验')
            condition('硬冲突','阻断','不可例外放行','已占用资源与时间冲突持续执行')
            condition('软偏好冲突','授权且填写说明','AuthorizedReason','业务保存接口核验实际授权与调整说明','软偏好',True)
            for key,label in [('max_per_day','每日次数上限'),('window_days','入口默认天数'),('page_size','入口每页条数')]:
                if cfg.get(key) is not None:condition(label,cfg[key],cfg[key],'仅影响入口默认展示，可自行调整日期' if key!='max_per_day' else '每日实际安排总数实时核验')
            if not out['preview']:out['preview']=[dict(name=label,value=cfg.get(key),result='尚未设置' if cfg.get(key) is None else '入口默认值，不是治疗日期限制') for key,label in [('window_days','默认展示天数'),('page_size','默认条数')]]
        out['sources']=items
        out['checks']=[dict(name='本版模拟',passed=result.get('simulation_passed',False),evidence='当前内容摘要一致' if result.get('simulation_digest')==digest(data) else '内容变化或尚未模拟')]
        out['impact']=[dict(name=domain or '业务域',scope=doc.department or doc.company,result='应用于生效后的新业务；已执行、已签署及历史记录不覆盖')]
        current=rule_runtime_state(doc)
        if current.get('superseded_by'):out['sources'].append(dict(name='已审核后继版本',strategy='新版本到点后使用新约束，原版本不叠加',evidence=current['superseded_by']+' / '+current['superseded_at'],requirement='保留旧版历史',expected='保留旧版历史',actual=current['runtime_status'],result=current['runtime_status']))
        if domain=='消息':
            delivery=native_listing('alert_deliveries',page_size=20,company=doc.company,department=doc.department)
            out['receipts']=[dict(channel_status=row.get('status'),business_status='须查询原站内业务处理状态',next_action='查询原消息；不新建任务',name=row['name']) for row in delivery['rows']]
    if doc.kind in {'interface_mapping','protocol_test'}:
        out['protocol_tests']=[dict(row,evidence='缺少字段：'+','.join(row.get('missing') or []) if row.get('missing') else '本地映射输入与预期逐字段比对；非外部联调回执') for row in result.get('mapping_test',{}).get('rows',[])] or data.get('test_results') or []
        out['preview']=out['protocol_tests']
    if doc.kind=='migration':
        migration=result.get('migration_validation') or {}
        out['checks']=migration.get('rows',[]);out['preview']=out['checks']
        out['failed_checks']=[dict(row,remediation='修正原始索引、对应就诊/疗程及缺失原件后重新核验') for row in out['checks'] if not row.get('passed')]
        by_id={(row.get('kind'),row.get('name')):row for row in out['checks']}
        out['sources']=[dict(name=row['source_id'],relationship=' / '.join(str(row.get(key) or '—') for key in ('kind','patient_id','encounter_id','episode_id')),result='索引通过，原件仍待核验' if by_id.get((row['kind'],row['source_id']),{}).get('passed') else '待核对或未通过') for row in data.get('source_rows') or []]
        out['receipts']=[dict(stage='来源索引核验',status='Passed' if migration.get('index_passed') else 'Pending',actor_name=frappe.db.get_value('User',migration['actor'],'full_name') if migration.get('actor') else None,at=migration.get('at'),evidence=migration.get('notice'))] if migration else []
    if doc.module_code=='05':
        if doc.kind!='migration':out['sources']=[dict(name=label,value=data.get(key) or '未配置',verification='仅配置登记，正式适配器未接入',result='NotConfigured') for key,label in [('system','目标系统'),('provider','厂商'),('protocol_version','协议版本'),('configuration_reference','服务器凭据位置')]]
        if doc.kind=='connection':out['checks']=[dict(name='正式厂商适配器',evidence='未接入，不能以HTTPS地址或配置引用判断连接成功。',passed=False),dict(name='凭据核验',evidence='凭据只保存在服务器，尚无正式适配器进行核验。',passed=False)]
        receipt=result.get('last_original_request') or {}
        if receipt:out['receipts']=[dict(stage='原请求查询',status=receipt.get('provider_status') or receipt.get('technical_status') or 'Queried',actor_name=frappe.db.get_value('User',frappe.session.user,'full_name'),at=doc.modified,evidence=receipt.get('notice') or '已由原业务服务重新核验来源权限')]
    return out


def source_datasets(module,source,native_value,company,department):
    if module!='05':return {}
    out={'exchange_chain':[],'archive_receipts':[],'report_references':[]}
    if not native_value:
        return {}
    if company and native_value.get('company')!=company or department and (native_value.get('department') or native_value.get('clinical_department'))!=department:
        frappe.throw('当前原对象不属于所选机构或科室，已阻止沿用旧处理上下文，请重新选择来源。',frappe.PermissionError)
    # Safe source projection contains no payload, credential, patient name or raw URL.
    context={key:native_value.get(key) for key in ('name','modified','creation','status','request_id','action','integration_request_service') if native_value.get(key) is not None}
    out['context']=facts({**native_value,'source_name':native_value['name'],'source_version':str(native_value.get('modified') or ''),
        'business_type':native_value.get('business_type') or native_value.get('action') or native_value.get('kind') or source,
        'request_id':native_value.get('request_id') or native_value['name'],
        'technical_status':native_value.get('technical_status') or (native_value.get('status') if source in {'integration_logs','alert_deliveries'} else '不以技术状态推定业务完成'),
        'business_status':native_value.get('business_status') or ('未提供可验证业务回执' if source=='integration_logs' else native_value.get('status'))})
    out['sources']=[dict(name=key,value=value,result='原来源记录值；不推定业务完成',verification='按原来源权限调阅') for key,value in context.items()]
    out['receipts']=[dict(stage='原业务状态',status=native_value.get('status') or '已登记原请求',actor_name=native_value.get('actor_name') or native_value.get('author_name'),at=native_value.get('modified'),evidence='签署与归档须分别核验；未提供正式厂商证据')]
    if source in {'orders','clinical_records'}:
        out['archive_receipts']=[dict(source_name=native_value['name'],signature_status='NotConfigured',archive_status='未提供正式归档回执',allowed_action='核对原文书及原版本，不重复发起签署')]
        out['report_references']=[dict(source_name=native_value['name'],type=native_value.get('kind') or '康复医嘱',reference_mode='受控原文书引用；正式外部报告跳转尚未配置')]
    for key,label in (('creation','原请求登记'),('modified','原来源最后更新时间')):
        if native_value.get(key):out['exchange_chain'].append(dict(name=label,action=label,creation=native_value[key],request_id=native_value.get('request_id') or native_value['name'],status=native_value.get('status'),source_name=native_value['name'],business_type=native_value.get('action') or native_value.get('kind') or native_value.get('integration_request_service') or source,business_status='原业务状态待独立核验',next_action='查询原请求，不重建业务',allowed_action='查询原请求'))
    return out
