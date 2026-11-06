"""Read-only release smoke; logs only module status, never clinical identifiers."""
import argparse
from pathlib import Path
import frappe,rehab

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--qa',action='store_true');args=parser.parse_args()
    root=Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v6-candidate' if args.qa else '/home/zyd/frappe/rehab-bench/apps/rehab')
    assert Path(rehab.__file__).resolve().is_relative_to(root)
    frappe.init('test_rehab_outday_20261101' if args.qa else 'rehab.myyr.top');frappe.connect();frappe.set_user('Administrator')
    frappe.local.session.data.csrf_token='v9-read-only-release-smoke'
    try:
        assert frappe.conf.db_name==('test_rehab_outday_20261101' if args.qa else 'rehab_20261022')
        assert not frappe.conf.get('rehab_pro_frontend_disabled'),'Rehab Pro frontend is disabled'
        from rehab import treatment_v9_api as A
        boot=A.bootstrap();assert boot['version']=='v9-treatment-20261106'
        assert boot['capabilities']['treatment_modules']==['01','02','03','04','05','06']
        assert len(boot['capabilities']['patient_modules'])==5 and len(boot['capabilities']['clinical_modules'])==6
        options=A.options();assert options['date'] and options['timezone']
        for menu in ('01','02','03','04','05','06'):
            queue=A.queue(menu,{},1);assert isinstance(queue['rows'],list)
            print('V9_READ_ONLY_MODULE_'+menu+'_OK',flush=True)
        from rehab.treatment_v9_models import no_query,permission
        from rehab.treatment_v9_patient_models import permission as delegation_permission
        assert no_query()=='1=0' and permission() is False and delegation_permission() is False
        print('V9_READ_ONLY_AUTH_AND_EXISTING_MENU_CAPABILITIES_OK',flush=True)
    finally:frappe.db.rollback();frappe.destroy()

if __name__=='__main__':main()
