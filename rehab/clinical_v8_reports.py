"""Read-only reports, independent amendments/void review and audited outputs."""
from rehab.function_access import business_whitelist
import base64,html,json
from urllib.parse import quote
import frappe
from frappe.utils import now_datetime,get_datetime
from rehab import clinical_v8_store as S
from rehab import clinical_v8_assessment as A8
from rehab.assessment_history_sources import read as read_report
from rehab.assessment_rules import digest,snapshot_from_task
from rehab.clinical_v8_rules import comparable,assessment_answers
from rehab.protocol_api import version


def marker(name,lock=False):
    if not getattr(frappe.db,'table_exists',lambda _:False)(S.RECORD):return dict(status='Current')
    if lock:
        names=[r[0] for r in frappe.db.sql("select name from `tabRehab Clinical Workspace` where kind='ReportChange' and source_doctype='Rehab Assessment Task' and source_name=%s and status in ('Effective','Voided') order by creation desc, name desc limit 1 for update",(name,))]
    else:
        names=frappe.get_all(S.RECORD,filters={'kind':'ReportChange','source_doctype':'Rehab Assessment Task','source_name':name,'status':['in',['Effective','Voided']]},pluck='name',order_by='creation desc, name desc',limit_page_length=1)
    if not names:return dict(status='Current')
    doc=frappe.get_doc(S.RECORD,names[0],for_update=lock);value=json.loads(doc.content_json)
    return dict(status='Voided' if value['change_type']=='Void' else 'Superseded',record=doc.name,digest=doc.content_digest,modified=str(doc.modified))


def assert_usable(task):
    if marker(task.name)['status']!='Current':frappe.throw('原评估版本已作废或被正式修订替代，请核对现行报告；历史原件持续保留。')


def queue(filters,page):
    from rehab.clinical_v8_api import records
    if filters.get('view')=='changes':return records(['ReportChange'],filters,page)
    value=A8.queue(dict(filters,view='completed'),page)
    for row in value['rows']:
        state=marker(row['name']);row['report_validity']=state['status'];row['marker']=state
    return value


def detail(name):
    if frappe.db.exists(S.RECORD,name):
        doc=S.read(name,kind='ReportChange');value=S.public(doc);value['original']=detail(doc.source_name)
        value['can_review']=doc.status=='Pending Review' and doc.reviewer==frappe.session.user and doc.author!=frappe.session.user and S.clinical()
        return value
    task,record,definition,native=read_report(name,complete=False)
    if task.docstatus!=1 or task.status!='Completed':frappe.throw('本任务尚无完整的内部归档报告。')
    key=A8.encounter(task);state=marker(name);wrapper=A8.wrapper(task)
    result=dict(task=S.plain(S.V.serial(S.V.labels(dict(S.V.serial(A8.A._public_task(task)))))),report=S.plain(record),definition=S.plain(definition),
        encounter_key=key,validity=state,workspace_report=S.public(wrapper) if wrapper else None,
        signature=dict(verified=bool(task.get('signature_verified')),status=task.get('signature_status'),archive_status=wrapper.status if wrapper else '内部数据已归档',
            notice='内部评估数据归档、医护签署验证和医院正式病历归档分别核对。'),
        amendments=[])
    for row in frappe.get_all(S.RECORD,filters={'kind':'ReportChange','source_name':name},pluck='name',order_by='creation desc',limit_page_length=100):result['amendments'].append(S.public(S.read(row)))
    return result


def impact(name):
    task,_,_,_=read_report(name,complete=False);result=[]
    criteria={'patient':task.patient,'encounter_key':A8.encounter(task),'kind':['in',['Goal','Plan','Path','MDT','Summary']]}
    for row in frappe.get_all(S.RECORD,filters=criteria,pluck='name',limit_page_length=1001):
        doc=S.read(row)
        if name not in doc.content_json:continue
        result.append(dict(name=doc.name,kind=doc.kind,title=doc.title,status=doc.status,responsible=doc.responsible or doc.author,modified=str(doc.modified)))
    if len(result)>1000:frappe.throw('引用记录超过可核验范围，请按疗程处理。')
    for row in frappe.get_list('Rehab Protocol Use',filters={'source_assessment':name,'patient':task.patient,'company':task.company},fields=['name','actor','status','modified'],limit_page_length=1001):
        result.append(dict(name=row.name,doctype='Rehab Protocol Use',kind='Protocol',title='原生康复方案引用',status=row.status,responsible=row.actor,modified=str(row.modified)))
    if len(result)>1000:frappe.throw('引用记录超过可核验范围，请按疗程处理。')
    return result


def preview(action,data):
    if action=='comparison':
        names=data['names']
        if not isinstance(names,list) or not 2<=len(names)<=10 or len(set(names))!=len(names):frappe.throw('请选择2至10份不同报告。')
        values=[detail(name) for name in names];records=[]
        for value in values:
            task=value['task'];records.append(dict(patient=task['patient'],encounter_key=value['encounter_key'],template_digest=task['template_digest'],scale_min=task['scale_min'],scale_max=task['scale_max'],score_algorithm=task['score_algorithm']))
        ok,notice=comparable(records)
        if any(v['validity']['status']!='Current' for v in values):ok=False;notice='包含已作废或被替代的报告，只可分别调阅原件。'
        ordered=sorted(values,key=lambda v:(v['task'].get('assessed_at') or '',v['task']['name']))
        changes=[]
        if ok:
            for before,after in zip(ordered,ordered[1:]):changes.append(dict(before=before['task']['name'],after=after['task']['name'],difference=after['task']['total_score']-before['task']['total_score']))
        return dict(comparable=ok,notice=notice,reports=ordered,differences=changes)
    if action=='impact':
        values=impact(data['name']);return dict(rows=values,token=digest([data['name'],marker(data['name']),values]),notice='作废与修订保留原答案、签名和既往执行。引用处生成核对事项，不删除历史。')
    if action=='output':
        report=detail(data['name']);return dict(report=report,rights=output_rights('Rehab Assessment Task',data['name'],report['task']['patient'],data.get('mode','print')),
            token=digest([report['task']['name'],report['task']['modified'],report['validity'],data.get('mask','code_only'),data.get('mode','print')]))
    frappe.throw('报告预览动作无效。')


def output_rights(doctype,name,patient,mode):
    if mode not in ('print','export'):frappe.throw('输出方式无效。')
    for dt,key in ((doctype,name),('Patient',patient)):
        if not frappe.has_permission(dt,mode,doc=key):S.deny('需同时具备本报告与患者的原生打印/导出权限。')
    return True


def command(action,data,request):
    if action in ('report_request_change','report_update_change'):
        task,record,definition,_=read_report(data['source'],complete=False)
        if not S.can_write():S.deny()
        if task.docstatus!=1 or task.status!='Completed':frappe.throw('只能对既有冻结评估报告申请修订或作废。')
        assert_usable(task)
        content=dict(data['content'])
        if set(content)-{'change_type','reason','facts','occurred_at','conclusion','recommendations','answers','reviewer'}:frappe.throw('修订申请字段无效。')
        if content.get('change_type') not in ('Revision','Void'):frappe.throw('请选择修订或作废。')
        for key,label in [('reason','具体原因'),('facts','事实与依据')]:S.rule(S.text,content.get(key,''),label)
        if not content.get('occurred_at') or get_datetime(content['occurred_at'])>now_datetime():frappe.throw('事实发生时间须有效且不能晚于当前医院时间。')
        content['source']=dict(name=task.name,template_digest=task.template_digest,modified=str(task.modified),record_digest=record['record_digest'])
        if content['change_type']=='Revision':
            if not content.get('conclusion') and not content.get('recommendations') and not content.get('answers'):frappe.throw('请填写拟修订内容。')
            if content.get('answers'):content['proposed_score']=S.rule(assessment_answers,definition,content['answers'],True)
        if action=='report_update_change':
            doc=S.read(data['name'],True,'ReportChange')
            if doc.author!=frappe.session.user or doc.source_name!=task.name:S.deny('只能补充本人原申请，不能改绑原报告。')
            if json.loads(doc.content_json)['change_type']!=content['change_type']:frappe.throw('修订与作废不能互相改为另一类型。')
            S.edit(doc,data['expected_modified'],content,'Change Request Supplemented')
        else:
            doc=S.create('ReportChange','评估'+('作废' if content['change_type']=='Void' else '修订')+'申请',content,task.company,task.patient,A8.encounter(task),
                source_doctype='Rehab Assessment Task',source_name=task.name,responsible=task.assigned_to)
        return dict(name=doc.name,status=doc.status),S.refs_for(doc)+[dict(kind='assessment',name=task.name)],dict(patient=task.patient,encounter=A8.encounter(task))
    if action=='report_output':
        value=preview('output',data);S.V.validate_token(value['token'],data['token'])
        report=value['report'];task=report['task'];purpose=S.rule(S.text,data.get('purpose',''),'输出用途')
        mask=data.get('mask')
        if mask not in ('code_only','full'):frappe.throw('请选择身份字段范围。')
        title='康复评估报告';content=dict(source=dict(doctype='Rehab Assessment Task',name=task['name'],modified=task['modified']),mask=mask,mode=data.get('mode','print'),purpose=purpose,validity=report['validity'],report=report)
        output=S.create('Output',title,content,task['company'],task['patient'],report['encounter_key'],source_doctype='Rehab Assessment Task',source_name=task['name'])
        return prepare_output(output,report_html(report,mask),data.get('format','pdf'))
    doc=S.read(data['name'],True,'ReportChange');content=json.loads(doc.content_json)
    if action=='report_submit_change':
        assert_usable(A8.A._read_task(doc.source_name))
        S.submit(doc,data['expected_modified'],data['reviewer'],data.get('note',''))
    elif action=='report_review':
        A8.A._read_task(doc.source_name,lock=True)
        if data['decision']=='approve':
            assert_usable(A8.A._read_task(doc.source_name))
            check=preview('impact',dict(name=doc.source_name));S.V.validate_token(check['token'],data['token'])
        S.review(doc,data['expected_modified'],data['decision'],data['note'])
        if data['decision']=='approve' and content['change_type']=='Void':
            doc.status='Effective';S.save(doc,'Original Report Marked Void','原件留存，现行引用必须复核。')
            for row in check['rows']:
                if row.get('doctype')=='Rehab Protocol Use':S.V.notify_user(row['responsible'],'关联评估报告已作废，请核对原方案及医嘱','/rehab/03/02?record='+doc.source_name,'Rehab Assessment Task',doc.source_name)
                else:S.notify(S.read(row['name']),row['responsible'],'关联评估报告已作废，请核对原引用')
    else:frappe.throw('报告办理动作无效。')
    return dict(name=doc.name,status=doc.status),S.refs_for(doc)+[dict(kind='assessment',name=doc.source_name)],dict(patient=doc.patient,encounter=doc.encounter_key)


def report_html(value,mask):
    task=value['task'];esc=lambda x:html.escape(str(x if x is not None else ''))
    patient=task['patient'] if mask=='code_only' else task.get('patient_name','')+' · '+task['patient']
    body='<h1>康复功能评估报告</h1><p>'+esc(patient)+'　就诊 '+esc(value['encounter_key'])+'</p>'
    body+='<p>报告 '+esc(task['name'])+'　冻结规则 '+esc(task['template_digest'])+'</p>'
    body+='<div class="warning">'+esc('作废原件，仅供历史调阅' if value['validity']['status']=='Voided' else '系统内归档数据；CA签名及医院正式归档尚未验证')+'</div>'
    body+='<table><thead><tr><th>题项</th><th>原始分值</th><th>评分依据</th></tr></thead><tbody>'
    for row in task['responses']:body+='<tr><td>'+esc(row['parameter'])+'</td><td>'+esc(row.get('score') if row.get('answered') else '未评')+'</td><td>'+esc(row.get('description'))+'</td></tr>'
    body+='</tbody></table><h2>专业结论</h2><p>'+esc(task['conclusion'])+'</p><h2>后续建议</h2><p>'+esc(task['recommendations'])+'</p>'
    body+='<p>实际评估时间 '+esc(task.get('assessed_at'))+'　生成时间 '+esc(now_datetime())+'</p>'
    return html_shell(body)


def html_shell(body):return '<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><style>body{font-family:"Noto Sans CJK SC","WenQuanYi Zen Hei",sans-serif;font-size:12px;color:#162f46;padding:24px}h1{text-align:center;font-size:22px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #d9e0e8;padding:9px;text-align:left}.warning{padding:14px;border:2px solid #b93427;color:#a82720;margin:16px 0}p{white-space:pre-wrap;overflow-wrap:anywhere}</style><body>'+body+'</body></html>'


def prepare_output(doc,body,format):
    if format not in ('pdf','html'):frappe.throw('输出格式无效。')
    if format=='pdf':
        from frappe.utils.pdf import get_pdf
        payload=get_pdf(body,options={'disable-javascript':None})
        if not payload.startswith(b'%PDF-'):frappe.throw('未生成可校验的PDF，请保留原请求核对。')
    else:payload=body.encode('utf-8')
    from frappe.utils.file_manager import save_file
    with S.controlled():file=save_file('rehab-clinical-'+doc.name+'.'+format,payload,S.RECORD,doc.name,is_private=1)
    value=json.loads(doc.content_json);value.update(file=file.name,file_url=file.file_url,file_digest=digest(base64.b64encode(payload).decode()),format=format)
    S.edit(doc,str(doc.modified),value,'Output File Generated');doc.status='Prepared';S.save(doc,'Output Prepared')
    return dict(name=doc.name,status=doc.status,download_url='/api/method/rehab.clinical_v8_reports.download?name='+quote(doc.name),message='已生成指定版本的受控输出文件；未声称已经实际打印或对外发送。'),S.refs_for(doc),dict(patient=doc.patient,encounter=doc.encounter_key)


def order_output(order,key,data,request):
    if not order.has_permission('print') or not frappe.has_permission('Patient','print',doc=order.patient):S.deny('缺少本次医嘱或患者的打印权限。')
    from rehab.eligibility import order_readiness
    valid = order_readiness(order)['effective']
    if not valid and not data.get('historical'):frappe.throw('当前版本尚不能输出有效治疗单；历史调阅须明确选择历史标记。')
    if type(data.get('copies')) is not int or not 1<=data['copies']<=5:frappe.throw('打印份数须为1至5。')
    S.rule(S.text,data.get('printer',''),'目标打印机')
    prior=frappe.db.count(S.RECORD,{'kind':'Output','source_doctype':'Rehab Order','source_name':order.name})
    if prior:S.rule(S.text,data.get('reason',''),'重打原因')
    value=dict(source=dict(doctype='Rehab Order',name=order.name,modified=str(order.modified),digest=order.order_digest),mode='print',mask='full',copies=data['copies'],printer=data['printer'],reason=data.get('reason',''),print_sequence=prior+1,historical=not valid)
    doc=S.create('Output','康复治疗条码打印单',value,order.company,order.patient,key,source_doctype='Rehab Order',source_name=order.name)
    import io,barcode
    from barcode.writer import SVGWriter
    svg=barcode.get('code128',order.name,writer=SVGWriter()).render({'write_text':False}).decode('utf-8')
    body='<h1>康复治疗单</h1><div class="warning">'+('当前有效医嘱，执行前仍须核验' if valid else '历史或未生效版本，仅供调阅，禁止凭此执行')+'</div>'
    body+='<p>'+html.escape(order.patient_name)+'　'+html.escape(key)+'</p><p>'+html.escape(order.therapy_type)+'　'+html.escape(order.name)+'</p>'+svg+'<p>版本摘要 '+html.escape(order.order_digest or '未提交草稿')+'</p>'
    return prepare_output(doc,html_shell(body),data.get('format','pdf'))


@business_whitelist(methods=['GET'])
def download(name):
    name=S.V.ident(name);owned=frappe.db.get_value(S.RECORD,{'name':name,'kind':'Output','author':frappe.session.user},['name','content_digest'],as_dict=True)
    try:
        S.access();doc=S.read(name,kind='Output');value=json.loads(doc.content_json)
        if doc.author!=frappe.session.user:S.deny('输出文件仅供本次申请人下载。')
        source=value['source'];output_rights(source['doctype'],source['name'],doc.patient,value['mode'])
        if source['doctype']=='Rehab Assessment Task':
            current=detail(source['name'])
            if current['validity']!=value['validity']:frappe.throw('报告状态已变化，请重新生成带现行或作废标记的文件。')
        else:
            from rehab.clinical_v8_orders import native
            actual,_=native(source['name'])
            if str(actual.modified)!=source['modified']:frappe.throw('医嘱版本已变化，请重新核对输出。')
        file=frappe.get_doc('File',value['file'])
        if not file.is_private or file.attached_to_doctype!=S.RECORD or file.attached_to_name!=doc.name or file.file_url!=value['file_url']:S.deny()
        content=file.get_content()
        if isinstance(content,str):content=content.encode('utf-8')
        if digest(base64.b64encode(content).decode())!=value['file_digest']:frappe.throw('输出文件摘要不一致。')
        S.log(doc,'Output Downloaded','下载时已再次核对本人、患者和原始版本授权。')
        frappe.db.commit()
        frappe.local.response.update(filename='rehab-clinical-'+doc.name+'.'+value['format'],filecontent=content,type='download',display_content_as='attachment')
    except (frappe.PermissionError,frappe.ValidationError):
        if owned:
            # Revoked source access must not require reading or logging patient content.
            with S.controlled():frappe.get_doc(dict(doctype=S.EVENT,record=name,actor=frappe.session.user,action='Output Download Denied',after_digest=owned.content_digest,snapshot_json='{}',note='当前授权、原始版本或文件完整性核验未通过。')).insert(ignore_permissions=True)
            frappe.db.commit()
        raise
