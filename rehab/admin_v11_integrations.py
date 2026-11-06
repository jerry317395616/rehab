"""V11 rule publication and source-bound integration evidence.

All clinical writes go through their existing professional services. A transport
log or saved endpoint is never treated as a verified clinical business receipt.
"""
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
    if action=='submit' and doc.kind in {'interface_mapping','protocol_test'}:
        result=parsed(doc.result_json).get('mapping_test') or {}
        if result.get('digest')!=digest(data) or not result.get('passed'):frappe.throw('请完成当前协议版本的全部映射样例，再提交复核。')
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
    if domain=='医嘱':return dict(runtime='rehab.integrations.require_signature_provider',constraints=cfg,clinical_gate_preserved=True,
        provider_status='NotConfigured',notice='独立审核的门禁配置已登记；CA未接入时仍阻断治疗与计费，配置发布不代表医嘱已签署。')
    if domain=='排程':return dict(runtime='rehab.admin_runtime.assert_schedule',defaults_runtime='rehab.admin_runtime.schedule_defaults',constraints=cfg,
        notice='每日次数上限与原生硬约束共同核验；默认展示天数和条数仅影响入口，不限制实际可选日期。')
    return dict(runtime='rehab.admin_runtime.message_channel_allowed',constraints=cfg,in_app_preserved=True,
        notice='对新预警的原生外部通知队列执行渠道范围；沿用原接收人、同意记录和业务键。配置不代表已发送、送达或本人已读。')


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
    return doc.get('company'),doc.get('department') or doc.get('clinical_department')


def native_projection(source,doc):
    from rehab.admin_sources import SOURCES,available_fields,display_users
    keys=[key for key,_ in available_fields(doc.doctype,SOURCES[source][1])]+['name','modified','creation']
    result={key:doc.get(key) for key in keys};result['_source']=doc.doctype
    result['source_version']=str(doc.modified)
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
        out['preview']=result.get('rows') or []
        binding=result.get('native_rule') or {}
        out['sources']=facts(binding)
        out['checks']=facts(dict(simulation_passed=result.get('simulation_passed',False),
            same_version=result.get('simulation_digest')==digest(data),clinical_gate='保留原生临床及资源门禁'))
    if doc.kind in {'interface_mapping','protocol_test'}:
        out['protocol_tests']=result.get('mapping_test',{}).get('rows',[])
        out['preview']=out['protocol_tests']
    if doc.kind=='migration':
        migration=result.get('migration_validation') or {}
        out['checks']=migration.get('rows',[]);out['preview']=out['checks'];out['receipts']=facts(migration)
    if doc.module_code=='05':
        out['sources']=out.get('sources',[])+facts(not_configured(data.get('system') or data.get('source_system')))
        receipt=result.get('last_original_request') or {}
        if receipt:out['receipts']=facts(receipt)
    return out


def source_datasets(module,source,native_value,company,department):
    if module!='05':return {}
    out={'exchange_chain':[],'archive_receipts':[],'report_references':[]}
    if not native_value:
        out['sources']=facts(not_configured())
        return out
    # Safe source projection contains no payload, credential, patient name or raw URL.
    context={key:native_value.get(key) for key in ('name','modified','creation','status','request_id','action','integration_request_service') if native_value.get(key) is not None}
    out['sources']=facts(context)
    out['receipts']=facts(dict(technical_status=native_value.get('status'),business_verified=False,
        provider_status='NotConfigured',notice='原生技术状态不等同于业务成功、有效签署或正式归档。'))
    for key,label in (('creation','原请求登记'),('modified','原来源最后更新时间')):
        if native_value.get(key):out['exchange_chain'].append(dict(name=label,action=label,creation=native_value[key],request_id=native_value.get('request_id') or native_value['name'],status=native_value.get('status')))
    return out
