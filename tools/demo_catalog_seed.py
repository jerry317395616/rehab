"""Provision and exercise the demo price book with the real financial APIs."""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import secrets
from uuid import NAMESPACE_URL,uuid5
import frappe
from frappe.utils import now_datetime,nowdate

DATASET='REHAB_DEMO_PRICE_20261108_V1'
NOTE='【演示】本地软件演练价格与映射，不是医院HIS收费标准、真实资质或医保支付依据。'
PEOPLE={
 'editor':('陈知行','Rehab Price Administrator'),
 'reviewer':('周明澈','Rehab Price Reviewer'),
 'clinical':('林雨晴','Rehab Price Clinical Reviewer'),
}


def request(key):return str(uuid5(NAMESPACE_URL,DATASET+':'+key))


@contextmanager
def acting(user):
    old=frappe.session.user;frappe.set_user(user)
    try:yield
    finally:frappe.set_user(old)


def provision():
    from frappe.permissions import add_permission
    from frappe.installer import update_site_config
    from rehab import demo_catalog as DC
    from rehab.billing_v11_catalog_rules import catalogue_row
    assert frappe.local.site in DC.SITES and frappe.db.exists('Company',DC.COMPANY)
    path=Path('/tmp')/(DATASET+'-'+frappe.local.site+'.json')
    secret=Path('/tmp')/(DATASET+'-credentials-'+frappe.local.site+'.json')
    state=json.loads(path.read_text()) if path.exists() else dict(dataset=DATASET,site=frappe.local.site,users={},projects=[],mappings={})
    assert state['dataset']==DATASET and state['site']==frappe.local.site
    credentials=json.loads(secret.read_text()) if secret.exists() else {}
    source_role='Rehab Demo Price Source Reader'
    if not frappe.db.exists('Role',source_role):frappe.get_doc(dict(doctype='Role',role_name=source_role,desk_access=1)).insert(ignore_permissions=True)
    for dt,fields in {'Company':['default_currency'],'Therapy Type':['item','disabled','is_billable','therapy_type'],
                      'Item':['item_code','disabled','is_sales_item','stock_uom'],'UOM':[],'Currency':[],'Medical Department':[]}.items():
        meta=frappe.get_meta(dt);levels={0}|{meta.get_field(f).permlevel or 0 for f in fields if meta.get_field(f)}
        for level in levels:
            if not frappe.db.exists('Custom DocPerm',{'parent':dt,'role':source_role,'permlevel':level}):add_permission(dt,source_role,level,'read')
    for role,(name,permission) in PEOPLE.items():
        account='rehab.demo.price.'+role+'.20261108@example.invalid'
        if not frappe.db.exists('User',account):
            password=secrets.token_urlsafe(32)
            frappe.get_doc(dict(doctype='User',email=account,first_name='【演示】'+name,enabled=1,user_type='System User',
                send_welcome_email=0,new_password=password,roles=[dict(role=permission),dict(role=source_role),
                    *([dict(role='Rehab Clinical Reviewer')] if role=='clinical' else [])])).insert(ignore_permissions=True)
            credentials[role]=dict(user=account,password=password)
        else:
            user=frappe.get_doc('User',account)
            assert user.enabled and user.user_type=='System User' and user.full_name.startswith('【演示】')
            user.add_roles(permission,source_role,*(['Rehab Clinical Reviewer'] if role=='clinical' else []))
        state['users'][role]=account
        permit(account,'Company',DC.COMPANY)
        if role=='clinical':
            root=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+frappe.local.site+'.json').read_text())['objects']
            for index in range(60):permit(account,'Patient',root[f'patient-{index}']['name'])
    if credentials:secret.write_text(json.dumps(credentials),encoding='utf-8');secret.chmod(0o600)
    group=frappe.db.get_value('Item Group',{'is_group':0},'name')
    if not frappe.db.exists('UOM','次'):frappe.get_doc(dict(doctype='UOM',uom_name='次',must_be_whole_number=1)).insert(ignore_permissions=True)
    labels={'Rehab':('运动治疗','关节活动训练','平衡训练','步态训练','作业治疗','言语训练'),
            'TCM':('针刺治疗','推拿治疗','拔罐治疗','艾灸治疗','熏蒸治疗','穴位贴敷')}
    if not state['projects']:
        for category in ('Rehab','TCM'):
            for index in range(60):
                code=f'DEMO-BILL-{category.upper()}-{index+1:03}'
                label=f'【演示】收费样本·{labels[category][index%6]} {index+1:03}'
                name=frappe.db.get_value('Therapy Type',{'therapy_type':label},'name')
                if not name:
                    doc=frappe.get_doc(dict(doctype='Therapy Type',therapy_type=label,item_code=code,item_name=label,
                        item_group=group,is_billable=1,disabled=0,default_duration=20,rate=0,description=NOTE)).insert(ignore_permissions=True)
                    name=doc.name
                item=frappe.get_doc('Item',frappe.db.get_value('Therapy Type',name,'item'))
                assert item.item_code==code and item.item_name.startswith('【演示】') and not item.is_stock_item
                if item.stock_uom!='次':item.stock_uom='次';item.save(ignore_permissions=True)
                state['projects'].append(dict(therapy=name,item=item.name,category=category,index=index,label=label,code=code))
    assert len(state['projects'])==120
    for value in state['projects']:
        for account in state['users'].values():
            permit(account,'Therapy Type',value['therapy']);permit(account,'Item',value['item'])
    root=Path(frappe.get_site_path('private','files')).resolve();folder=root/'rehab-demo-catalog'
    assert not folder.is_symlink();folder.mkdir(parents=True,exist_ok=True);folder.chmod(0o700)
    file=folder/(DATASET+'.json');assert not file.is_symlink()
    if file.exists():pack=DC.validate_pack(json.loads(file.read_text(encoding='utf-8')))
    else:
        currency=frappe.db.get_value('Company',DC.COMPANY,'default_currency')
        pack=dict(schema='rehab-demo-catalog-v1',company=DC.COMPANY,version=DATASET,batches=[])
        for value in state['projects']:
            row=catalogue_row(dict(code=value['code'],label=value['label'],native_item=value['item'],uom='次',currency=currency,
                source_version=DATASET,rate=str(30+5*(value['index']%12)),amount_precision=2,rounding='HALF_UP',
                effective_from=nowdate()+' 00:00:00',effective_to='',disabled=False))
            pack['batches'].append(dict(key=value['category']+'-'+str(value['index']+1),row=row))
        DC.validate_pack(pack);file.write_text(json.dumps(pack,ensure_ascii=False,sort_keys=True),encoding='utf-8');file.chmod(0o600)
    config=dict(enabled=True,company=DC.COMPANY,filename=file.name,sha256=hashlib.sha256(file.read_bytes()).hexdigest())
    existing=frappe.conf.get(DC.KEY)
    assert not existing or existing==config,'已有不同的演示目录配置；不能覆盖现有来源'
    update_site_config(DC.KEY,config);frappe.local.conf[DC.KEY]=config
    frappe.clear_cache();frappe.db.commit();save(path,state)
    return path,state


def permit(user,doctype,name):
    if not frappe.db.exists('User Permission',dict(user=user,allow=doctype,for_value=name)):
        frappe.get_doc(dict(doctype='User Permission',user=user,allow=doctype,for_value=name,apply_to_all_doctypes=1)).insert(ignore_permissions=True)


def save(path,state):
    frappe.db.commit();path.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8');path.chmod(0o600)


def seed():
    from rehab import billing_v11_api as A,billing_v11_catalog as C,billing_v11_store as S,demo_catalog as DC
    path,state=provision()
    def cmd(action,data,key):return A.command(action,request(key),dict(company=DC.COMPANY,**data))
    with acting(state['users']['editor']):
        for index in range(121):
            value=cmd('catalog.import_preview',{},'source-preview-'+str(index))
            if value.get('no_changes'):break
            doc=S.read(value['name'])
            result=cmd('catalog.import_confirm',dict(name=doc.name,expected_modified=str(doc.modified),confirmed=True),'source-confirm-'+str(index))
            assert result['status']=='Completed' and result['content']['counts']['Completed']==1
            save(path,state)
            if (index+1)%20==0:print(json.dumps(dict(stage='catalogue_import',completed_batches=index+1)),flush=True)
        else:raise AssertionError('演示目录来源未在完整上限内结束')
        # Returned/draft/review/published examples are persisted through the same
        # public commands used by the UI; no native workflow flags are forced.
        for value in state['projects']:
            key=value['code'];doc_name=state['mappings'].get(key)
            if not doc_name:
                cats=[d for d in C.internal_docs(DC.COMPANY,['CatalogItem']) if S.value(d)['row']['code']==key]
                assert len(cats)==1
                created=cmd('catalog.mapping_save',dict(category=value['category'],therapy_type=value['therapy'],catalog_record=cats[0].name,
                    source_unit='次',units_per_charge='1',department='',valid_from=str(now_datetime()+timedelta(hours=2)),valid_to='',
                    reason=NOTE+' 一次演示完成量对应一个演示计费单位。'),'mapping-'+key)
                doc_name=created['name'];state['mappings'][key]=doc_name;save(path,state)
            doc=S.read(doc_name)
            if value['index']>=10 and doc.status=='Draft':
                cmd('catalog.mapping_submit',dict(name=doc.name,expected_modified=str(doc.modified),reviewer=state['users']['reviewer'],
                    **(dict(clinical_reviewer=state['users']['clinical']) if value['category']=='TCM' else {})),'mapping-submit-'+key);save(path,state)
            if value['index']>=20:
                doc=S.read(doc_name)
                if value['category']=='TCM' and doc.status=='Pending Review' and not S.value(doc).get('clinical_review'):
                    with acting(state['users']['clinical']):
                        cmd('catalog.mapping_clinical_review',dict(name=doc.name,expected_modified=str(doc.modified),decision='approve',confirmed=True,
                            reason=NOTE+' 仅复核虚构软件样本的单位一致性，不构成真实临床资质或处方审核。'),'mapping-clinical-'+key)
                    save(path,state)
                doc=S.read(doc_name)
                if doc.status=='Pending Review':
                    with acting(state['users']['reviewer']):
                        cmd('catalog.mapping_review',dict(name=doc.name,expected_modified=str(doc.modified),decision='approve',confirmed=True,
                            reason=NOTE+' 独立核对演示来源、计量及范围；不代表医院正式价格批准。'),'mapping-review-'+key)
                    save(path,state)
        statuses=Counter(S.read(name).status for name in state['mappings'].values())
        print(json.dumps(dict(passed=True,institution=DC.COMPANY,local_source_only=True,
                              catalog_items=len(C.internal_docs(DC.COMPANY,['CatalogItem'])),mappings=len(state['mappings']),
                              source_batches=len(C.internal_docs(DC.COMPANY,['CatalogSync'])),draft_mappings=statuses['Draft'],
                              pending_review_mappings=statuses['Pending Review'],reviewed_demo_mappings=statuses['Published'],
                              real_his_authority_claimed=False),ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True);p.add_argument('--apply',action='store_true');args=p.parse_args()
    if (args.site=='rehab.myyr.top')!=args.apply:raise RuntimeError('正式站须明确使用 --apply')
    frappe.init(args.site);frappe.connect()
    try:frappe.set_user('Administrator');seed()
    finally:frappe.db.rollback();frappe.destroy()
