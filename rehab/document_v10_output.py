"""Version-marked, field-limited output with revocable download authorization."""
import base64,html,json
from datetime import timedelta
from urllib.parse import quote
import frappe
from frappe.utils import now_datetime,get_datetime
from rehab import document_v10_store as S
from rehab.document_v10_signing import export_allowed,progress,current
from rehab.assessment_rules import digest

def render(doc,mask):
    from rehab.document_v10_documents import detail
    from rehab.clinical_v8_reports import html_shell
    view=detail(doc.name);esc=lambda x:html.escape(str(x or ''))
    patient=doc.patient if mask=='code_only' else view['patient_name']+' · '+doc.patient
    body='<h1>'+esc(doc.title)+'</h1><p>'+esc(patient)+'　文书 '+esc(doc.name)+' V'+str(doc.revision)+'</p>'
    body+='<p>签署：'+esc(view['signature_status'])+'　归档：'+esc(view['archive_status'])+'</p>'
    body+='<p>正文摘要 '+esc(doc.content_digest)+'</p>'
    for section in view['sections']:
        body+='<h2>'+esc(section['title'])+'</h2><p>'+esc(section.get('text'))+'</p>'
        if section.get('rows'):
            for row in section['rows']:
                fields={k:v for k,v in row.items() if k not in ('patient_name','patient','actor','assigned_to','recorded_by','company','encounter','encounter_key','source_stamp')}
                body+='<p>'+esc('；'.join(str(v) for v in fields.values() if v is not None and not isinstance(v,(list,dict))))+'</p>'
    body+='<p>本件状态以所列版本及核验时间为准；手写确认不等同CA签名。生成时间 '+esc(now_datetime())+'</p>'
    return html_shell(body)

def generate(doc,data):
    mode=data.get('mode','export');mask=data.get('mask');fmt=data.get('format','pdf')
    if not export_allowed(doc,mode):S.deny('调阅权限不包含文书和患者打印或导出权限。')
    if mask not in ('code_only','full') or fmt not in ('pdf','html'):frappe.throw('请选择明确输出范围和PDF或HTML格式。')
    purpose=S.rule(S.text,data.get('purpose',''),'输出用途');body=render(doc,mask)
    if fmt=='pdf':
        from frappe.utils.pdf import get_pdf
        payload=get_pdf(body,options={'disable-javascript':None})
        if not payload.startswith(b'%PDF-'):frappe.throw('PDF生成失败，请保留本次原请求核查。')
    else:payload=body.encode('utf-8')
    state=progress(doc,False)
    output=S.create('Output','文书授权输出',dict(source_digest=doc.content_digest,mode=mode,mask=mask,format=fmt,purpose=purpose,expires_at=str(now_datetime()+timedelta(hours=1)),signature_status=state['signature_status'],archive_status=state['archive_status']),doc.company,doc.patient,doc.encounter_key,doc.patient_episode or '',S.RECORD,doc.name)
    from frappe.utils.file_manager import save_file
    with S.controlled():file=save_file('rehab-document-'+output.name+'.'+fmt,payload,S.RECORD,output.name,is_private=1)
    content=S.value(output);content.update(file=file.name,file_url=file.file_url,file_digest=digest(base64.b64encode(payload).decode()))
    S.edit(output,str(output.modified),content,'Output Generated');output.status='Prepared';S.save(output,'Output Ready')
    return dict(name=doc.name,output=output.name,status='Prepared',download_url='/api/method/rehab.document_v10_output.download?name='+quote(output.name),expires_at=content['expires_at'],message='已生成本版本受控文件，下载时重新核验授权。')

@frappe.whitelist(methods=['GET'])
def download(name):
    output=S.read(name,kind='Output');content=S.value(output);doc=S.read(output.source_name);current(doc)
    if not export_allowed(doc,content['mode']) or get_datetime(content['expires_at'])<=now_datetime():S.deny('输出授权已撤销或到期。')
    state=progress(doc,False)
    if doc.content_digest!=content['source_digest'] or state['signature_status']!=content['signature_status'] or state['archive_status']!=content['archive_status']:frappe.throw('文书版本或签署归档状态已变化，请重新生成。')
    file=frappe.get_doc('File',content['file'])
    if not file.is_private or file.attached_to_doctype!=S.RECORD or file.attached_to_name!=output.name or file.file_url!=content['file_url']:S.deny()
    payload=file.get_content();payload=payload.encode('utf-8') if isinstance(payload,str) else payload
    if digest(base64.b64encode(payload).decode())!=content['file_digest']:frappe.throw('输出文件完整性核验失败。')
    S.log(output,'Output Downloaded','下载时核验患者、来源版本及独立输出权限。');frappe.db.commit()
    frappe.local.response.update(filename='rehab-document-'+output.name+'.'+content['format'],filecontent=payload,type='download',display_content_as='attachment')
