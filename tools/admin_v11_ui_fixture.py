"""Create editable synthetic drafts for every administration form in private QA."""
import json,uuid
from pathlib import Path
import frappe,rehab
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102');SITE='test_rehab_adminv11_20261106'
def main():
    assert Path(rehab.__file__).resolve().is_relative_to(O/'admin-v11-candidate')
    frappe.init(SITE);frappe.connect()
    try:
        assert frappe.conf.db_name==SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
        from rehab import admin_api as A
        from rehab.admin_policy import KINDS
        f=json.loads((O/'admin-v11-fixture.json').read_text());frappe.set_user(f['users']['admin']['user'])
        records={};nonce=uuid.uuid4().hex[:6]
        for kind,module in KINDS.items():
            data=dict(title='【演示】V11界面验收 '+kind+' '+nonce,company=f['company'],department=f['department'],
                scope='【演示】独立测试环境办理范围，不能用于临床',purpose='【演示】界面及业务一致性验收',reviewer=f['users']['reviewer']['user'])
            if kind=='role_profile':data.update(role_name='界面验收岗位'+nonce,scope_mode='existing_native',matrix=[dict(doctype='Rehab Order',read=True,write=False,create=False,print=False,export=False,if_owner=True)])
            if kind=='rule':data.update(domain='排程',configuration=dict(window_days=15,page_size=20,require_qualification=True,require_capacity=True,hard_conflict='Block',soft_conflict='AuthorizedReason'))
            if kind=='dictionary':data.update(target_doctype='Medical Department',authority='Local',code='UI-'+nonce,label='【演示】界面验收科室'+nonce)
            if kind=='security_issue':data['check_record']=f['security_check'];data['responsible']=f['users']['responsible']['user']
            if kind=='release':data.update(business_approver=f['users']['business']['user'],it_approver=f['users']['reviewer']['user'],responsible=f['users']['ops']['user'])
            value=A.command(module,kind,'save',str(uuid.uuid4()),data=data)
            records[kind]=value['name']
        frappe.db.commit()
        identity=A.project(frappe.get_doc('Rehab Admin Record',f['identity']))
        sources={'staff':identity['data']['staff']}
        for module,source in [('01','employees'),('01','departments'),('01','teams'),('01','shifts'),('02','roles'),('03','therapy_types'),('03','acupoints'),('03','resources'),('04','screening_rules'),('04','scheduling_rules'),('05','integration_logs'),('05','clinical_records'),('05','orders'),('05','alert_deliveries'),('06','activity_logs'),('06','admin_events'),('06','audit_outputs'),('07','error_logs')]:
            listing=A.list_records(module,source=source)
            if listing['rows']:sources[source]=listing['rows'][0]['name']
        (O/'admin-v11-ui-fixture.json').write_text(json.dumps(dict(records=records,sources=sources,release=f['release'],security_issue=f['security_issue'],restore=f['restore']),ensure_ascii=False))
        (O/'admin-v11-ui-fixture.json').chmod(0o600)
        print('ADMIN_V11_UI_SYNTHETIC_DRAFTS '+str(len(records)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
if __name__=='__main__':main()
