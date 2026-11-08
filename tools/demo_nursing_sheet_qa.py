"""Ward scope, print preview, history and scan regressions; isolated rollback only."""
import json,sys
from uuid import uuid4
import frappe
from frappe.utils import now_datetime
from demo_nursing_sheet_seed import Seed,NOTE,DAY,COMPANY,DEPARTMENT,READER
from demo_personal_workspace_seed import acting


def run():
    from rehab import nursing_workspace_api as W,nursing_sheet as Q,treatment_v9_store as S,scheduling_api as T,care_print as P,ward_nursing_api as A,ward_nursing_scope as R
    seed=Seed();base=seed.base;manager=base.state['users']['manager'];nurse=base.state['users']['nurse-0'];lead=base.state['users']['lead'];checks=[]
    args=dict(company=COMPANY,department=DEPARTMENT,starts_on=base.billing['date'],ends_on=DAY,scope='visible',view='treatments')
    parent=base.name('treatment-verify-0');other=base.name('treatment-verify-1');old=frappe.db.get_value(T.TASK,{'rehab_order':base.original('order-0'),'status':'Completed'},'name');assert old
    executions=frappe.db.count('Rehab Treatment Execution');fees=frappe.db.count('Rehab Billing Workspace',{'kind':'Fee'})
    def check(label,value):assert value,label;checks.append(label);print('PASS '+label,file=sys.stderr,flush=True)
    def reject(label,fn):
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError,frappe.TimestampMismatchError,frappe.AuthenticationError):frappe.clear_messages()
        else:raise AssertionError(label)
        checks.append(label);print('PASS '+label,file=sys.stderr,flush=True)
    with acting(manager):
        q=W.queue(args);check('ward schedule returns actual native sources with at least fifty patients',q['total']>=50 and q['patients']>=50 and len(q['rows'])==20)
        completed=W.queue(dict(args,treatment_status='Completed'));check('execution status filter returns actual completed native appointments',completed['total']>=50 and all(row['status']=='Completed' for row in completed['rows']))
        reject('ward query refuses invalid treatment statuses',lambda:W.queue(dict(args,treatment_status='invented')))
        reject('ward query refuses an overlong date range',lambda:W.queue(dict(args,starts_on='2026-01-01')))
        reject('ward query refuses injected filters',lambda:W.queue(dict(args,ignore_permissions=1)))
        check('native nursing list independently exposes actual treatment state',all(row['treatment_task_status']=='Scheduled' for row in W.queue(dict(args,view='verify',treatment_status='Scheduled'))['rows']))
        body=seed.output_body(0);preview=W.sheet_preview(body);sheet=preview['sheet'];doc=S.read(seed.name('sheet-0'));code=Q.encode(doc.name,sheet)
        check('visible preview includes original patient admission bed project and frequency',all(sheet.get(k) for k in ('patient_name','inpatient_record','bed_name','therapy_type','frequency')))
        reject('preview-only barcode is not an execution source',lambda:W.resolve(preview['preview_code']))
        reject('boolean copies are not treated as one print',lambda:W.sheet_preview(dict(body,copies=True)))
        reject('reprinting requires an explicit reason',lambda:W.sheet_preview(dict(body,reprint_reason='')))
        reject('print generation requires confirmation of the actual preview',lambda:W.command('nursing_sheet_print',str(uuid4()),dict(body,token=preview['token'],confirmed=False)))
        reject('invalid preview digest cannot generate a sheet',lambda:W.command('nursing_sheet_print',str(uuid4()),dict(body,token='old',confirmed=True)))
        reject('nonobject preview input returns controlled feedback',lambda:W.sheet_preview([]))
        count=frappe.db.count(S.RECORD,{'kind':'Output'});reply=W.command('nursing_sheet_print',seed.token('sheet-0'),dict(body,token=preview['token'],confirmed=True))
        check('same request returns its original output without duplicating files',reply['result']['name']==doc.name and frappe.db.count(S.RECORD,{'kind':'Output'})==count)
        check('original sheet receipt can be recovered',W.receipt('nursing_sheet_print',seed.token('sheet-0'))['found'])
        frappe.db.savepoint('sheet_void');before=doc.content_json;expected=str(doc.modified);key=str(uuid4())
        reject('voiding refuses a stale output version',lambda:W.command('nursing_sheet_void',str(uuid4()),dict(name=doc.name,expected_modified='old',reason=NOTE)))
        reject('voiding requires a reason',lambda:W.command('nursing_sheet_void',str(uuid4()),dict(name=doc.name,expected_modified=expected,reason='')))
        request=dict(name=doc.name,expected_modified=expected,reason=NOTE+' 回滚作废核验')
        cancelled=W.command('nursing_sheet_void',key,request)
        check('logical void retains original file contents and an audit reason',cancelled['result']['voided'] and frappe.db.get_value(S.RECORD,doc.name,'content_json')==before and any(row['action']=='Nursing Sheet Voided' and row['note']==request['reason'] for row in S.history(S.read(doc.name))))
        check('void request is idempotent and recoverable',W.command('nursing_sheet_void',key,request)==cancelled and W.receipt('nursing_sheet_void',key)['found'])
        check('voided QR is explicitly historical',not W.resolve(code)['current'])
        reject('execution lookup refuses a voided sheet',lambda:P.resolve_task(code))
        frappe.db.rollback(save_point='sheet_void')
        payload=Q.decode(code);check('formal QR payload contains clinical identification rather than only an opaque task ID',payload['patient_name']==sheet['patient_name'] and payload['inpatient_record']==sheet['inpatient_record'] and payload['bed']==sheet['bed_name'] and payload['therapy_type']==sheet['therapy_type'] and payload['frequency']==sheet['frequency'])
        changed=dict(sheet,patient_name='【演示】非原患者姓名');reject('changed patient text is rejected against the immutable source output',lambda:W.resolve(Q.encode(doc.name,changed)))
        reject('malformed QR bytes return controlled feedback',lambda:W.resolve('RHB-SHEET:not-valid-encoding'))
        check('legacy nursing barcodes remain readable',W.resolve('RHB-NURSE:'+base.name('output-0'))['detail']['nursing']['name']==base.name('nursing-verify-0'))
    with acting(nurse):
        rows=W.queue(args)['rows'];check('ward nurse remains limited by native patient permissions',bool(rows) and all(row['patient']==base.original('patient-0') for row in rows))
        check('ward scope includes completed therapy without a nursing assignment',A.detail(old)['task']['status']=='Completed')
        reject('ward role does not grant another patient clinical source',lambda:A.detail(other))
        check('assigned nurse can resolve their own patient sheet',W.resolve(code)['source_kind']=='treatment')
        check('ward nurse can preview a full printable sheet for their authorized patient',W.sheet_preview(body)['sheet']['inpatient_record']==base.original('admission-0'))
        reject('ward nurse cannot preview another patient printable sheet',lambda:W.sheet_preview(seed.output_body(1)))
        reject('one patient permission cannot resolve another patient QR',lambda:W.resolve(Q.encode(seed.name('sheet-1'),json.loads(frappe.get_doc(S.RECORD,seed.name('sheet-1')).content_json)['basis']['sheet'])))
        reject('ward reading does not allow receiving treatment on behalf of its therapist',lambda:T.change_task(parent,'accept',str(frappe.db.get_value(T.TASK,parent,'modified'))))
        reject('ward reading does not grant original order write permission',lambda:frappe.get_doc('Rehab Order',base.name('order-0')).check_permission('write'))
        frappe.get_roles(nurse);frappe.db.savepoint('ward_role');frappe.db.delete('Has Role',{'parent':nurse,'parenttype':'User','role':R.ROLE})
        reject('fresh ward role withdrawal overrides cached roles on older unassigned treatment',lambda:A.detail(old))
        check('withdrawn ward role retains only actual existing nursing duties',all(row['name']!=old for row in W.queue(args)['rows']))
        frappe.db.rollback(save_point='ward_role')
        frappe.db.savepoint('ward_department');frappe.db.delete('User Permission',{'user':nurse,'allow':'Medical Department'})
        reject('ward access requires explicit current department permissions',lambda:A.detail(old))
        frappe.db.rollback(save_point='ward_department')
        frappe.db.savepoint('ward_company');frappe.db.delete('User Permission',{'user':nurse,'allow':'Company'})
        reject('ward access requires explicit current institution permissions',lambda:A.detail(old))
        frappe.db.rollback(save_point='ward_company')
    with acting(lead):check('explicitly scoped ward nurse can query all sixty authorized ward patients',W.queue(args)['patients']>=60)
    with acting(base.billing['users']['therapist-001']):
        check('original treatment scanner accepts a current QR for its own appointment',P.resolve_task(code)['treatment_task']==parent)
        frappe.db.savepoint('sheet_accept')
        with acting(nurse):
            nursing=base.name('nursing-verify-0')
            W.command('nursing_check',str(uuid4()),dict(nursing_task=nursing,expected_modified=str(frappe.db.get_value('Rehab Nursing Task',nursing,'modified')),identity_checked=1,project_checked=1,frequency_checked=1,note=NOTE+' 回滚核对后测试原生接单'))
        T.change_task(parent,'accept',str(frappe.db.get_value(T.TASK,parent,'modified')))
        check('normal therapist acceptance preserves the identity barcode for actual execution',Q.resolve(code)['current'] and P.resolve_task(code)['treatment_task']==parent)
        frappe.db.rollback(save_point='sheet_accept')
    with acting(manager):
        frappe.db.savepoint('bed_transfer')
        with acting('Administrator'):
            oldbed=seed.name('bed-0');unit=frappe.get_doc('Healthcare Service Unit',oldbed)
            new=frappe.get_doc(dict(doctype='Healthcare Service Unit',healthcare_service_unit_name='【演示】治疗单回滚转床 '+uuid4().hex,company=COMPANY,service_unit_type=unit.service_unit_type,is_group=0,inpatient_occupancy=1,service_unit_capacity=1,occupancy_status='Vacant')).insert()
            admission=frappe.get_doc('Inpatient Record',base.original('admission-0'));admission.transfer(new.name,str(now_datetime()),leave_from=oldbed)
        stale=W.resolve(code);check('native bed transfer marks the previous sheet as historical',not stale['current'])
        reject('actual execution lookup refuses the old bed source',lambda:P.resolve_task(code))
        reject('bed change invalidates the previous visible preview',lambda:W.command('nursing_sheet_print',str(uuid4()),dict(body,token=preview['token'],confirmed=True)))
        Q.read_output(frappe.get_doc(S.RECORD,seed.name('sheet-0')),printing=True);check('original file remains authorized historical evidence after transfer',True)
        frappe.db.rollback(save_point='bed_transfer');check('rolling back the test fixture restores current source resolution',W.resolve(code)['current'])
        frappe.db.savepoint('bed_missing')
        with acting('Administrator'):
            admission=frappe.get_doc('Inpatient Record',base.original('admission-0'));admission.transfer(None,str(now_datetime()),leave_from=seed.name('bed-0'))
        reject('missing current bed is never invented for a complete treatment sheet',lambda:W.sheet_preview(body))
        frappe.db.rollback(save_point='bed_missing')
        check('printing and scanning do not create treatment executions or fees',executions==frappe.db.count('Rehab Treatment Execution') and fees==frappe.db.count('Rehab Billing Workspace',{'kind':'Fee'}))
    with acting('Guest'):reject('guest cannot read ward patient arrangements',lambda:W.queue(args))
    return dict(passed=True,site=frappe.local.site,count=len(checks),checks=checks,rollback_only=True,new_treatment_executions=False,new_fees=False,hospital_ca=False)


if __name__=='__main__':
    frappe.init('test_rehab_adminv11_20261106');assert frappe.conf.db_name=='test_rehab_adminv11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails;frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
