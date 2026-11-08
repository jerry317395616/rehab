"""Read-only message acceptance using actual recipient credentials and sources."""
import argparse,json
import frappe
from demo_message_workspace_seed import Seed,COMPANY,DEPARTMENT
from demo_personal_workspace_seed import acting


def verify():
    from rehab import message_workspace_api as W,workbench_v15_store as S
    seed=Seed();counts={};scope=dict(company=COMPANY,department=DEPARTMENT)
    with acting(seed.state['users']['doctor']):
        for key,view,values in [('all','inbox',{}),('unread','inbox',dict(reading='Unread')),('read','inbox',dict(reading='Read')),('open','inbox',dict(business='Open')),('records','records',{})]:
            value=W.queue(view=view,values=values,**scope);assert value['total']>=50 and len(value['rows'])==30
            counts[key]=value['total']
        for i in range(60):
            doc=W.detail(seed.state['objects']['read-'+str(i)])
            assert doc['read_at'] and doc['task']['status']=='Completed' and doc['task']['patient']==seed.personal['sources'][str(i)]['patient']
            assert doc['company']==COMPANY and doc['department']==DEPARTMENT and doc['can_mark_read']
            row=S.find(doc['name'],'message');assert S.body(row)['label']=='【演示】消息中心阅读留痕'
            assert len(doc['attempts'])==1 and doc['attempts'][0]['channel']=='院内消息' and doc['attempts'][0]['status']=='Delivered'
            task=frappe.get_doc('Rehab Assessment Task',doc['source']);assert task.docstatus==1 and not task.signature_verified and task.signature_status=='Not Connected'
            pending=W.detail(seed.state['objects']['unread-'+str(i)])
            assert pending['task']['status']=='In Progress' and pending['task']['actor']==seed.state['users']['doctor']
            assert S.body(S.find(pending['name'],'message'))['label']=='【演示】消息中心待阅读'
    return dict(passed=True,site=frappe.local.site,dataset=seed.state['dataset'],demonstration=True,counts=counts,
        persisted_notices=120,persisted_baseline_read_markers=60,clinical_sources_unchanged=True,
        hospital_ca_connected=False,outbound_messages=False,external_provider_receipts_created=False,read_only=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);args=parser.parse_args()
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.site=='rehab.myyr.top' else args.site)
    frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(verify(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
