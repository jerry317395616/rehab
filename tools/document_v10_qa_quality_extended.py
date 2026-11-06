"""Export revocation and genuine nonclinical review material acceptance, isolated QA only."""
import json,traceback,io,zipfile
from pathlib import Path
from uuid import uuid4
import frappe,rehab
from frappe.utils import add_days,nowdate
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[]
def switch(user):frappe.set_user(user);frappe.local.session.data.csrf_token='isolated-v10-quality-extended'
def check(label,value=True):
    assert value,label
    checks.append(label);print('PASS',label,flush=True)
def denied(fn):
    marker='deny_'+uuid4().hex[:10];frappe.db.savepoint(marker)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):frappe.db.rollback(save_point=marker);frappe.clear_messages();return True
    raise AssertionError('Expected rejection')
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import document_v10_api as A,document_v10_metrics as M,document_v10_store as S,knowledge_api as K
    fixture=O/'v9-treatment-fixture.json'
    if not fixture.exists():fixture=Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json')
    f=json.loads(fixture.read_text());made=json.loads((O/'v10-quality-results.json').read_text())['created'];reviewer=f['users']['receiver']['user']
    switch('Administrator');company=S.read(made['report']).company;task=made['task'];suffix=uuid4().hex[:8]
    cmd=lambda action,data:A.command(action,str(uuid4()),data)
    switch(reviewer)
    pack=cmd('metric_package_generate',dict(company=company,title='【演示】撤权下载验收 '+suffix,purpose='【演示】工程撤权测试',records=[dict(doctype='Rehab Assessment Task',name=task)],excluded=[],confirmed=True))['name'];frappe.db.commit()
    M.download_package(pack);check('assigned reviewer can download only current authorized snapshot',frappe.local.response.filecontent.startswith(b'PK'));frappe.local.response.clear();frappe.db.commit()
    switch('Administrator');frappe.get_doc('User',reviewer).remove_roles('Rehab Auditor');frappe.db.commit();frappe.clear_cache(user=reviewer);switch(reviewer)
    check('revoked source authority blocks previously generated package',denied(lambda:M.download_package(pack)))
    switch('Administrator');frappe.get_doc('User',reviewer).add_roles('Rehab Auditor');frappe.db.commit();frappe.clear_cache(user=reviewer)
    author='qa_v10_material_'+suffix+'@example.invalid'
    roles=[r.role for r in frappe.get_doc('User',f['users']['doctor']['user']).roles]
    roles=list(set(roles+['Rehab Manager','System Manager']))
    frappe.get_doc(dict(doctype='User',email=author,first_name='【演示】V10材料作者 '+suffix,enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role=r) for r in roles])).insert(ignore_permissions=True)
    export_role='QA V10 Material Export'
    if not frappe.db.exists('Role',export_role):frappe.get_doc(dict(doctype='Role',role_name=export_role,desk_access=1)).insert(ignore_permissions=True)
    from frappe.permissions import add_permission
    if not frappe.db.exists('Custom DocPerm',{'parent':'Rehab Knowledge Article','role':export_role,'permlevel':0}):add_permission('Rehab Knowledge Article',export_role,0,'export')
    if not frappe.db.exists('Custom DocPerm',{'parent':'User','role':export_role,'permlevel':0}):add_permission('User',export_role,0,'read')
    frappe.get_doc('User',author).add_roles(export_role);frappe.db.commit();frappe.clear_cache(user=author);switch(author)
    content=dict(schema='rehab-knowledge-v1',title='【演示】V10培训与系统操作说明 '+suffix,audience='Education',category='培训与系统说明',impairment='',tags=['工程验收'],summary='【演示】培训资料归集验收。',blocks=[dict(kind='Paragraph',key='intro',text='【演示】仅用于验证真实知识正文被收入评审包，无医疗指导内容。')],references=[],rights_basis='Original',rights_note='【演示】测试创建的原创操作说明。',public_access=False,review_due_on=add_days(nowdate(),30))
    article=K.create_article(company,content,'v10-material-'+suffix)['article']['name'];frappe.db.commit()
    K.change_article(article,str(K.read(K.ARTICLE,article).modified),'submit','【演示】独立发布核验',assigned_reviewer=reviewer);frappe.db.commit();switch(reviewer)
    K.change_article(article,str(K.read(K.ARTICLE,article).modified),'publish','【演示】完成知识发布核验',rights_confirmed=True,clinical_confirmed=True);frappe.db.commit()
    check('readable knowledge without export permission cannot be packed',denied(lambda:M.material(dict(doctype=K.ARTICLE,name=article))))
    switch(author);items=M.material_options(dict(company=company,search=suffix))['rows'];check('real training source appears in material selector',any(i['name']==article for i in items))
    package_data=dict(company=company,title='【演示】真实培训资料包 '+suffix,purpose='【演示】只验证工程材料归集',records=[dict(doctype=K.ARTICLE,name=article)],excluded=[])
    p=cmd('metric_package_generate',dict(package_data,confirmed=True))['name'];M.download_package(p)
    with zipfile.ZipFile(io.BytesIO(frappe.local.response.filecontent)) as z:
        packed=json.loads(z.read('evidence-001.json'))
        check('actual training source body and version are inside ZIP',packed['content']['blocks'][0]['text']==content['blocks'][0]['text'] and packed['version']==1)
        check('review package contains no private physical file locator','storage_key' not in json.dumps(packed))
    frappe.local.response.clear();frappe.db.commit()
    K.change_article(article,str(K.read(K.ARTICLE,article).modified),'withdraw','【演示】撤回材料来源测试');frappe.db.commit()
    check('withdrawn material invalidates current download authorization',denied(lambda:M.download_package(p)))
    frappe.db.commit();print('RESULT',len(checks),'passed 0 failed',flush=True)
    (O/'v10-quality-extended-results.json').write_text(json.dumps(dict(checks=checks,failures=[]),ensure_ascii=False))
finally:frappe.db.rollback();frappe.destroy()
