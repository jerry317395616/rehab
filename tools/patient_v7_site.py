"""Narrow additive metadata release; no role grants or production fixtures."""
import argparse,json,hashlib
from pathlib import Path
import frappe,rehab

OPS=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
PROD=Path('/home/zyd/frappe/rehab-bench/apps/rehab')

def counts():
    result={}
    for dt,field,key in [('Rehab Patient Operation',None,'operations'),('Rehab Treatment Hold','scope_starts_at','scoped_holds'),('Rehab Patient Episode','responsible_team','planned_episodes')]:
        result[key]=frappe.db.count(dt,{field:['is','set']} if field else {}) if frappe.db.table_exists(dt) and (not field or frappe.db.has_column(dt,field)) else 0
    return result

def permission_digest():
    rows=frappe.get_all('Custom DocPerm',fields=['*'],order_by='name')
    return hashlib.sha256(frappe.as_json(rows).encode()).hexdigest()

def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['snapshot','install','verify','activity','fallback']);p.add_argument('--qa',action='store_true');p.add_argument('--backup')
    args=p.parse_args();site='test_rehab_outday_20261101' if args.qa else 'rehab.myyr.top'
    root=OPS/'v6-candidate' if args.qa else PROD
    assert Path(rehab.__file__).resolve().is_relative_to(root)
    backup=Path(args.backup).resolve() if args.backup else None
    if backup:assert backup.parent==OPS and backup.name.startswith('antpro-v7-')
    frappe.init(site);frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name==('test_rehab_outday_20261101' if args.qa else 'rehab_20261022')
        if args.qa:assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
        if args.action=='snapshot':
            assert not args.qa and frappe.conf.maintenance_mode and backup
            (backup/'patient-before.json').write_text(json.dumps(dict(counts=counts(),permissions=permission_digest())))
        elif args.action=='install':
            assert args.qa or frappe.conf.maintenance_mode
            before=permission_digest()
            for slug in ('rehab_patient_operation','rehab_patient_episode','rehab_treatment_hold'):frappe.reload_doc('rehab','doctype',slug,force=True)
            from rehab.patient_v7_install import install
            install();frappe.db.commit();frappe.clear_cache()
            assert before==permission_digest(),'Hospital custom permissions must remain unchanged'
        elif args.action=='verify':
            import rehab.hooks as hooks
            assert hooks.app_home=='/rehab/02/01'
            for dt,fields in [('Rehab Treatment Hold',['therapy_type','scope_starts_at','scope_ends_at','scope_dimension','reason_category']),('Rehab Patient Episode',['responsible_team','responsible_physician','starts_on','ends_on','indication'])]:
                assert all(frappe.db.has_column(dt,f) for f in fields)
            assert frappe.db.table_exists('Rehab Patient Operation')
            assert not frappe.get_meta('Rehab Patient Operation').permissions
            if not args.qa:
                assert not frappe.db.exists('User',{'name':['like','qa_v6_admin_20261105_%']})
                assert backup and json.loads((backup/'patient-before.json').read_text())['permissions']==permission_digest()
        elif args.action=='activity':
            assert backup
            baseline=json.loads((backup/'patient-before.json').read_text())['counts']
            print(json.dumps(dict(new_business=any(v>baseline[k] for k,v in counts().items()))));return
        elif args.action=='fallback':
            from frappe.installer import update_site_config
            update_site_config('rehab_pro_frontend_disabled',1);frappe.clear_cache()
        print('V7_PATIENT_'+args.action.upper()+'_OK')
    finally:frappe.db.rollback();frappe.destroy()

if __name__=='__main__':main()
