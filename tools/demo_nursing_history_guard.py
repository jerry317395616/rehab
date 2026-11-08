"""Persist and compare original demo history before adding independent nursing cases."""
import argparse,hashlib,json
from pathlib import Path
import frappe


def sha(value):return hashlib.sha256(value).hexdigest()


def snapshot():
    from rehab.demo_adapter_scope import root
    folder=Path(frappe.get_site_path('private/files'))
    billing=json.loads((folder/'rehab-demo-billing/REHAB_DEMO_BILLING_20261108_V1-state.json').read_text())
    department=json.loads((folder/'rehab-demo-department/REHAB_DEMO_DEPARTMENT_20261109_V1-state.json').read_text())
    def name(value):return value['name'] if isinstance(value,dict) else value
    originals={}
    orders={name(value) for key,value in billing['objects'].items() if key.startswith('order-')}
    orders.update(name(value) for key,value in department['objects'].items() if key.startswith(('appointment-order-','review-')))
    for dt,filters in [('Rehab Order',{'name':['in',list(orders)]}),('Therapy Plan',{'rehab_order':['in',list(orders)]}),
        ('Rehab Treatment Task',{'rehab_order':['in',list(orders)]}),('Rehab Treatment Execution',{'rehab_order':['in',list(orders)]})]:
        names=frappe.get_all(dt,filters=filters,pluck='name',limit_page_length=2001);assert len(names)<=2000
        for n in names:originals[dt+'|'+n]=sha(json.dumps(frappe.get_doc(dt,n).as_dict(),sort_keys=True,ensure_ascii=False,default=str).encode())
    registry={p.name:sha(p.read_bytes()) for p in root().iterdir() if p.is_file()}
    return dict(site=frappe.local.site,originals=originals,site_configuration=sha(Path(frappe.get_site_path('site_config.json')).read_bytes()),private_registry=registry,
        treatment_executions=frappe.db.count('Rehab Treatment Execution'),fees=frappe.db.count('Rehab Billing Workspace',{'kind':'Fee'}))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('phase',choices=['before','after']);args=parser.parse_args()
    frappe.init('rehab.myyr.top');assert frappe.conf.db_name=='rehab_20261022';frappe.connect()
    try:
        frappe.set_user('Administrator');value=snapshot();path=Path(frappe.get_site_path('private/files/rehab-demo-nursing-history-before.json'));assert not path.is_symlink()
        if args.phase=='before':
            assert not path.exists();path.write_text(json.dumps(value,ensure_ascii=False));path.chmod(0o600)
        else:
            previous=json.loads(path.read_text());assert previous==value,'Original history, proof configuration or treatment/fee facts changed'
        print(json.dumps(dict(passed=True,stage=args.phase,original_documents=len(value['originals']),site_configuration_and_private_registry_byte_identical=args.phase=='after',treatment_and_fee_counts_preserved=args.phase=='after',read_only=args.phase=='after')))
    finally:frappe.db.rollback();frappe.destroy()
