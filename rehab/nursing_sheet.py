"""Versioned ward treatment sheets and source-bound, authenticated QR resolution."""
import base64,binascii,io,json,re
from html import escape
import frappe
from rehab import treatment_v9_store as S,scheduling_api as T,nursing_api as N,workbench_v15_store as B,ward_nursing_scope as W
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_rules import canonical
from rehab.assessment_rules import digest

PREFIX='RHB-SHEET:'
FIELDS={'v','output','patient','patient_name','inpatient_record','bed','therapy_type','frequency'}


def encode(output,sheet):
    value={key:sheet[key] for key in FIELDS-{'v','output','bed'}};value.update(v=1,output=output,bed=sheet['bed_name'])
    result=PREFIX+base64.urlsafe_b64encode(canonical(value).encode()).decode().rstrip('=')
    if len(result)>4096:raise ValueError('治疗单编码内容过长，请核对原项目名称及频次。')
    return result


def decode(code):
    try:
        if not isinstance(code,str) or not code.startswith(PREFIX) or len(code)>4096:raise ValueError()
        raw=code[len(PREFIX):]
        if not re.fullmatch('[A-Za-z0-9_-]+',raw):raise ValueError()
        value=json.loads(base64.urlsafe_b64decode(raw+'='*(-len(raw)%4)))
        if not isinstance(value,dict) or set(value)!=FIELDS or type(value['v']) is not int or value['v']!=1:raise ValueError()
        if any(not isinstance(value[k],str) or len(value[k])>500 for k in FIELDS-{'v'}):raise ValueError()
        if not re.fullmatch('[A-Za-z0-9_-]{1,140}',value['output']) or value['output']=='PREVIEW':raise ValueError()
        return value
    except (ValueError,TypeError,UnicodeError,KeyError,binascii.Error,RecursionError):raise ValueError('治疗单二维码格式无效，预览编码不能用于办理。') from None


def scope(name,printing=False):
    S.access();roles=B.roles()
    if not roles&{'Rehab Manager','Rehab Physician','Rehab Therapist','Rehab Nurse','Rehab Auditor'}:S.deny()
    if not fields_allowed(T.TASK,{'patient','company','department','therapy_type','rehab_order','starts_at','ends_at','status'}):S.deny('治疗单排程字段权限不完整。')
    task=T._read(name)
    actor=frappe.session.user;allowed=bool(roles&{'Rehab Manager','Rehab Auditor'})
    if 'Rehab Nurse' in roles:allowed|=W.allows(task.company,task.department) or bool(frappe.db.exists(N.TASK,{'treatment_task':task.name,'assigned_to':actor}))
    if 'Rehab Physician' in roles:allowed|=task.scheduled_by==actor
    if 'Rehab Therapist' in roles:
        from rehab.team_lead_scope import allows_task
        allowed|=task.assigned_to==actor or allows_task(task,actor)
    if not allowed:S.deny('治疗单不属于当前病区或本人获授权的治疗职责。')
    order=T._order(task.rehab_order)
    from rehab.treatment_hold_rules import order_encounter
    encounter=order_encounter(order);S.context(task.patient,encounter)
    if printing:
        task.check_permission('print')
        from rehab.care_print import printable_order
        printable_order(order.name)
    return task,order,encounter


def snapshot(task,order,printing=False):
    from rehab.inpatient_context import readable_document,current_admission
    needed={'patient','company','therapy_type','care_setting','inpatient_record','frequency'}
    if not fields_allowed('Rehab Order',needed) or not fields_allowed('Patient',{'patient_name','inpatient_record'}):S.deny('治疗单患者、就诊及频次字段权限不完整。')
    person=readable_document('Patient',task.patient,for_print=printing)
    if not person:S.deny('当前账号没有此患者的治疗单来源权限。')
    admission='';bed='';bed_name='';versions={'patient':str(person.modified)}
    if order.care_setting in ('Inpatient','Bedside'):
        context=current_admission(task.patient,task.company,order.inpatient_record,for_print=printing)
        if context['state']=='permission_denied':S.deny(context['message'])
        if context['state']!='current':frappe.throw('完整治疗单需要可核对的本次住院及有效床位：'+context.get('message','请核对住院来源。'))
        admission=context['admission'];bed=context['bed'];bed_name=context['bed_name']
        record=readable_document('Inpatient Record',admission,for_print=printing);unit=readable_document('Healthcare Service Unit',bed,for_print=printing)
        if not record or not unit:S.deny()
        versions.update(admission=str(record.modified),bed=str(unit.modified))
    if not person.patient_name or not order.frequency:frappe.throw('治疗单缺少患者姓名或原医嘱频次，请由有权限人员核对原始资料。')
    return dict(patient=task.patient,patient_name=person.patient_name,inpatient_record=admission,bed_id=bed,bed_name=bed_name,
        company=task.company,department=task.department,therapy_type=task.therapy_type,frequency=order.frequency,
        starts_at=str(task.starts_at),ends_at=str(task.ends_at),care_setting=order.care_setting,source_versions=versions)


def basis(data):
    if not isinstance(data,dict):frappe.throw('治疗单输出数据格式无效。')
    task,order,encounter=scope(data.get('treatment_task'),True)
    if not S.can_write():S.deny('当前只读岗位不能申请治疗单输出。')
    copies=data.get('copies',1)
    if type(copies) is not int or not 1<=copies<=10:frappe.throw('打印份数须为1至10的整数。')
    sheet=snapshot(task,order,True)
    purpose=S.rule(S.text,data.get('purpose'),'打印用途',True,1000)
    reason=S.rule(S.text,data.get('reprint_reason') or '','重打原因',False,2000)
    if frappe.db.exists(S.RECORD,{'kind':'Output','source_doctype':T.TASK,'source_name':task.name}) and not reason:frappe.throw('已存在治疗单输出，请登记本次重打原因。')
    value=dict(task=task.name,task_modified=str(task.modified),order=order.name,order_modified=str(order.modified),order_digest=order.order_digest,encounter=encounter,
        copies=copies,purpose=purpose,reprint_reason=reason,sheet=sheet)
    return task,order,encounter,value


def preview(data):
    task,order,encounter,value=basis(data)
    return dict(token=digest(value),sheet=value['sheet'],copies=value['copies'],preview_code=encode('PREVIEW',value['sheet']),
        task=task.name,task_status=task.status,encounter=encounter,order=order.name,order_status=order.status,
        message='预览编码不用于执行；确认生成后提供绑定原输出的正式编码。扫码只识别来源，实际执行及计费继续走原流程。')


def read_output(doc,printing=False):
    value=json.loads(doc.content_json)
    if doc.kind!='Output' or doc.source_doctype!=T.TASK or value.get('mode')!='nursing_sheet_print':S.deny()
    task,order,encounter=scope(doc.source_name,printing)
    original=value.get('basis') or {};sheet=original.get('sheet') or {}
    if (doc.patient,doc.company,doc.encounter_key,original.get('task'),original.get('order'),original.get('encounter'),sheet.get('patient'),sheet.get('company'))!=(task.patient,task.company,encounter,task.name,order.name,encounter,task.patient,task.company):S.deny('治疗单原始患者及就诊来源不一致。')
    if digest(value)!=doc.content_digest:frappe.throw('原治疗单摘要不一致。')
    from rehab.inpatient_context import readable_document
    if not fields_allowed('Patient',{'patient_name'}) or not fields_allowed('Rehab Order',{'frequency'}):S.deny()
    person=readable_document('Patient',sheet['patient'],for_print=printing)
    if not person:S.deny()
    if sheet.get('inpatient_record'):
        if not fields_allowed('Inpatient Record',{'patient','company','inpatient_occupancies'}):S.deny('原治疗单的住院及床位字段权限已变化。')
        record=readable_document('Inpatient Record',sheet['inpatient_record'],for_print=printing);bed=readable_document('Healthcare Service Unit',sheet['bed_id'],for_print=printing)
        if not record or not bed or record.patient!=task.patient or record.company!=task.company or bed.company!=task.company or not fields_allowed('Healthcare Service Unit',{'healthcare_service_unit_name'}):S.deny('原治疗单住院或床位来源权限已变化。')
    return task,order,encounter


def command(data):
    task,order,encounter,value=basis(data)
    if data.get('confirmed') not in (1,True):frappe.throw('请核对预览内容并确认本次输出。')
    if data.get('token')!=digest(value):frappe.throw('治疗单患者、床位、医嘱或排程版本已变化，请刷新预览。',frappe.TimestampMismatchError)
    doc=S.create('Output','康复患者治疗单',dict(mode='nursing_sheet_print',basis=value,format='html',native_refs=[]),task.company,task.patient,encounter,source_doctype=T.TASK,source_name=task.name,status='Draft')
    code=encode(doc.name,value['sheet'])
    import pyqrcode
    stream=io.BytesIO();pyqrcode.create(code,error='M',mode='binary',encoding='utf-8').svg(stream,scale=4,quiet_zone=4,xmldecl=False)
    svg=stream.getvalue().decode();sheet=value['sheet'];demo=sheet['patient_name'].startswith('【演示】')
    order_states={'Draft':'草稿','Pending Review':'待临床审核','Awaiting Signature':'待签章','Authorized':'已授权','Held':'已暂停','Stopped':'已停止','Completed':'已完成','Cancelled':'已取消'}
    task_states={'Scheduled':'待治疗','Accepted':'已接单','Completed':'治疗已完成','Not Completed':'治疗未完成','Cancelled':'已取消'}
    pairs=[('机构',sheet['company']),('患者姓名',sheet['patient_name']),('患者号',sheet['patient']),('住院号',sheet['inpatient_record'] or '门诊，不适用'),('床号',sheet['bed_name'] or '门诊，不适用'),('治疗项目',sheet['therapy_type']),('医嘱频次',sheet['frequency']),('医嘱状态',order_states.get(order.status,order.status)),('治疗状态',task_states.get(task.status,task.status)),('治疗开始',sheet['starts_at']),('治疗结束',sheet['ends_at']),('治疗任务',task.name),('科室',sheet['department']),('原医嘱',order.name),('输出号',doc.name),('生成时间',str(doc.creation)),('输出人',frappe.db.get_value('User',doc.author,'full_name') or '姓名未登记')]
    rows=''.join('<tr><th>'+escape(k)+'</th><td>'+escape(str(v))+'</td></tr>' for k,v in pairs)
    body='<html><meta charset="utf-8"><title>康复患者治疗单</title><style>body{font-family:sans-serif;font-size:12px}h1{font-size:20px}section{page-break-after:always}table{border-collapse:collapse;width:100%}th,td{border:1px solid #aaa;padding:4px;text-align:left}svg{width:95mm;height:95mm}</style><body>'
    content='<h1>康复患者治疗单'+('（演示）' if demo else '')+'</h1>'+('<p>【演示】虚构软件业务样本，不表示实际医疗、签章、计费或医院资质。</p>' if demo else '')+'<table>'+rows+'</table>'+svg+'<p>编码包含患者姓名、住院号、床号、项目及频次；按医院患者资料使用权限保管。本单保存生成时的来源快照，扫码后重新核验当前业务；打印不代表执行或收费完成。</p>'
    body+=''.join('<section>'+content+'</section>' for _ in range(value['copies']))+'</body></html>'
    from rehab.treatment_v9_records import prepare_output
    result,refs,extra=prepare_output(doc,body,'html')
    return dict(result,barcode=code,sheet=value['sheet']),refs,extra


def void(data):
    doc=S.read(data.get('name'),True,'Output');task,_,encounter=read_output(doc)
    S.version(doc,data.get('expected_modified'))
    if doc.status!='Prepared':frappe.throw('仅已生成且尚未作废的治疗单支持作废。')
    reason=S.rule(S.text,data.get('reason'),'作废原因',True,2000)
    doc.status='Cancelled';S.save(doc,'Nursing Sheet Voided',reason)
    return dict(name=doc.name,status=doc.status,voided=True,message='治疗单已作废，原文件及操作历史保留；原治疗和费用状态不变。'),S.refs_for(doc),dict(patient=task.patient,encounter=encounter)


def resolve(code):
    value=S.rule(decode,code);doc=frappe.get_doc(S.RECORD,value['output']);task,order,encounter=read_output(doc)
    body=json.loads(doc.content_json);original=body['basis']
    if code!=encode(doc.name,original['sheet']):frappe.throw('条码内容与原输出不一致，不能用于核验。')
    if doc.status!='Prepared':return dict(treatment_task=task.name,task_status=task.status,current=False,message='本次治疗单尚未生成或已经作废，请核对保留的输出历史并重新预览。')
    current=original['order_digest']==order.order_digest and original['order_modified']==str(order.modified)
    try:
        latest=snapshot(task,order)
        # Accepting/completing a task and unrelated source metadata updates do
        # not change the printed clinical identity. Rescheduling, patient name,
        # admission, bed, project and frequency changes still invalidate it.
        facts=lambda value:{k:v for k,v in value.items() if k!='source_versions'}
        current=current and facts(latest)==facts(original['sheet'])
    except frappe.ValidationError:frappe.clear_messages();current=False
    return dict(treatment_task=task.name,task_status=task.status,current=bool(current),message='治疗单来源与当前患者、床位和医嘱一致；仍须完成现场核验并按当前任务状态办理。' if current else '历史治疗单，患者、床位、医嘱或排程来源已更新；请重新预览并打印。')
