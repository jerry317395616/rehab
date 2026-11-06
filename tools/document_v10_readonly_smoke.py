"""Read-only V10 release validation; print no patient or operator identifiers."""
import argparse
from pathlib import Path
import frappe,rehab

def main():
    p=argparse.ArgumentParser();p.add_argument('--qa',action='store_true');args=p.parse_args()
    candidate='/home/zyd/frappe/operations/rehab-v10-20261106/candidate'
    assert Path(rehab.__file__).resolve().is_relative_to(candidate if args.qa else '/home/zyd/frappe/rehab-bench/apps/rehab')
    frappe.init('test_rehab_v10_20261106' if args.qa else 'rehab.myyr.top');frappe.connect();frappe.set_user('Administrator')
    frappe.local.session.data.csrf_token='v10-read-only-release-smoke'
    try:
        assert frappe.conf.db_name==('test_rehab_v10_20261106' if args.qa else 'rehab_20261022')
        assert not frappe.conf.get('rehab_pro_frontend_disabled')
        assert not frappe.conf.get('rehab_document_frontend_disabled')
        from rehab import document_v10_api as A
        boot=A.bootstrap();assert boot['version']=='v10-documents-20261106'
        assert boot['capabilities']['document_modules']==['01','02','03','04','05']
        assert len(boot['capabilities']['patient_modules'])==5 and len(boot['capabilities']['clinical_modules'])==6 and len(boot['capabilities']['treatment_modules'])==6
        options=A.options();assert options['date'] and options['timezone']
        for menu in ('01','02','03','04','05'):
            value=A.queue(menu,{},1);assert isinstance(value['rows'],list)
            print('V10_READ_ONLY_MODULE_'+menu+'_OK',flush=True)
        from rehab.document_v10_models import no_query,permission
        assert no_query()=='1=0' and permission() is False
        assert frappe.db.exists('Scheduled Job Type',{'method':'rehab.document_v10_metrics.activate_due_rules'})
        print('V10_READ_ONLY_EXISTING_CAPABILITIES_AND_PRIVATE_METADATA_OK',flush=True)
    finally:frappe.db.rollback();frappe.destroy()

if __name__=='__main__':main()
