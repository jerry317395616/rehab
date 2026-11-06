"""Read-only integration smoke for the exact merged V7/V8/V9/V10/V11 QA source."""
import hashlib
import json
from pathlib import Path
import frappe,rehab

SITE='test_rehab_adminv11_20261106'
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
ROOT=O/'admin-v11-candidate'


def main():
    assert Path(rehab.__file__).resolve().is_relative_to(ROOT)
    frappe.init(SITE);frappe.connect()
    checks=[]
    try:
        assert frappe.conf.db_name==SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
        fixture=json.loads((O/'admin-v11-fixture.json').read_text())
        frappe.set_user(fixture['users']['admin']['user']);frappe.local.session.data.csrf_token='isolated-read-only-smoke'
        from rehab import admin_api as A,patient_v7_api as P,clinical_v8_api as C,treatment_v9_api as T,document_v10_api as D,billing_v11_api as F
        from rehab import billing_v11_store as FS
        from rehab import clinical_v8_store as CS,treatment_v9_store as TS,document_v10_store as DS
        from rehab.admin_policy import RECORD,EVENT,COMMAND
        def writes():return dict(frappe.db.sql("SHOW SESSION STATUS WHERE Variable_name IN ('Com_insert','Com_update','Com_delete','Com_replace')"))
        before=writes()
        def yes(name):checks.append(name);print('PASS '+name,flush=True)
        for api,key,count in [(P,'patient_modules',5),(C,'clinical_modules',6),(T,'treatment_modules',6),(D,'document_modules',5)]:
            assert Path(api.__file__).resolve().is_relative_to(ROOT)
            value=api.bootstrap()
            assert value['user']==frappe.session.user and value['site']==SITE and len(value['capabilities'][key])==count
            yes(api.__name__.split('.')[-1]+' real session and expected modules')
        frappe.set_user('Administrator')
        frappe.local.session.data.csrf_token='isolated-read-only-smoke'
        value=F.bootstrap()
        assert value['user']=='Administrator' and set(value['capabilities']['billing_modules'])=={'01','02','03','04'}
        yes('released billing bootstrap and four financial workspaces retained')
        value=F.options()
        assert any(row['value']==fixture['company'] for row in value['companies'])
        for menu in ('01','02','03','04'):
            value=F.queue(menu,dict(company=fixture['company']),1)
            assert isinstance(value,dict) and isinstance(value.get('rows'),list)
            yes('released billing '+menu+' queue remains readable')
        frappe.set_user(fixture['users']['admin']['user'])
        frappe.local.session.data.csrf_token='isolated-read-only-smoke'
        for module in ('01','02','03','04','05','06','07'):
            value=A.options(module)
            assert isinstance(value['companies'],list) and any(row['value']==fixture['company'] for row in value['companies'])
            assert isinstance(value['users'],list) and value['sources']=={'his':'Not Configured','ca':'Not Configured','archive':'Not Configured'}
            yes('administration '+module+' actual source options and unconfigured vendor truth')
        owned={RECORD,EVENT,COMMAND,P.OPERATION,CS.RECORD,CS.EVENT,CS.OP,TS.RECORD,TS.EVENT,TS.OP,DS.RECORD,DS.EVENT,DS.OP,FS.RECORD,FS.EVENT,FS.OP}
        for name in sorted(owned):
            assert frappe.db.exists('DocType',name) and frappe.db.table_exists(name)
            meta=frappe.get_meta(name);assert meta.module=='Rehab' and not meta.custom
            slug=frappe.scrub(name);source=ROOT/'rehab/rehab/doctype'/slug/(slug+'.json')
            definition=json.loads(source.read_text(encoding='utf-8'));columns=set(frappe.db.get_table_columns(name))
            for field in definition['fields']:
                actual=meta.get_field(field['fieldname']);assert actual and actual.fieldtype==field['fieldtype'],name+' metadata differs from its owned source'
                if field['fieldtype'] not in {'Section Break','Column Break','Tab Break','HTML','Button','Table','Table MultiSelect','Fold','Heading','Image'}:assert field['fieldname'] in columns,name+' missing database column'
            yes(name+' metadata and database fields match app-owned JSON')
        for native in ('Patient','Healthcare Practitioner','Therapy Type','Patient Assessment Template','Company','Medical Department'):
            assert frappe.db.exists('DocType',native) and frappe.db.table_exists(native)
        yes('original clinical and hospital master DocTypes remain present')
        from rehab.billing_v11_files import permission,query
        for parent in (RECORD,CS.RECORD,TS.RECORD,DS.RECORD,FS.RECORD):
            assert permission(frappe._dict(attached_to_doctype=parent)) is False
            assert parent in query()
        yes('merged attachment guard chain retains all five protected workspaces')
        assert writes()==before,'Read-only smoke unexpectedly issued a business SQL mutation'
        yes('all combined checks issued zero INSERT UPDATE DELETE REPLACE statements')
        result=dict(site=SITE,read_only=True,production_touched=False,passed=len(checks),checks=checks,source_hashes={str(Path(api.__file__).relative_to(ROOT)):hashlib.sha256(Path(api.__file__).read_bytes()).hexdigest() for api in (A,P,C,T,D,F)})
        (O/'admin-v11-combined-smoke-report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print('ADMIN_V11_COMBINED_READ_ONLY_PASS '+str(len(checks)),flush=True)
    finally:frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
