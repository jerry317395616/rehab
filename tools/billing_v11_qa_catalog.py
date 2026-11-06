"""Real Frappe catalogue acceptance; run only on a muted, isolated V11 QA site.

Call run({company, therapy_type, unit, currency, editor, reviewer, clinical}).
The caller provisions explicit professional/native read roles. Only the external
HIS directory transport is stubbed; validation, permissions and DB writes are real.
"""
from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch
import frappe
from frappe.utils import now_datetime


def run(f):
    assert frappe.conf.db_name.startswith('test_rehab_v11_')
    assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import billing_v11_api as A,billing_v11_catalog as C,billing_v11_store as S
    company=f['company'];suffix=uuid4().hex[:8];checks=[];created={}
    initial=frappe.session.user
    def switch(user):
        frappe.set_user(user)
        frappe.local.session.data.csrf_token='isolated-v11-catalogue'
    def check(label,value=True):
        assert value,label
        checks.append(label)
    def denied(fn):
        key='catalog_qa_'+uuid4().hex[:8];frappe.db.savepoint(key)
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError):
            frappe.db.rollback(save_point=key);frappe.clear_messages();return True
        raise AssertionError('Expected rejection')
    def cmd(action,data,request=None):return A.command(action,request or str(uuid4()),dict(company=company,**data))
    def fresh(name):return dict(name=name,expected_modified=str(S.read(name).modified))
    try:
        switch('Administrator')
        item=frappe.db.get_value('Therapy Type',f['therapy_type'],'item')
        assert item
        current=now_datetime();effective=str(current+timedelta(hours=2))
        source=dict(code='QA-CATALOG-'+suffix,label='【演示】V11目录工程验收',native_item=item,uom=f['unit'],rate='60.00',currency=f['currency'],amount_precision=2,rounding='HALF_UP',source_version='QA-V1-'+suffix,effective_from=str(current-timedelta(days=1)),effective_to='',disabled=False)
        source2=dict(source,code='QA-CATALOG-B-'+suffix,label='【演示】V11异常单位',uom='QA-UNKNOWN-UNIT-'+suffix)
        payload=dict(source_system='【演示】隔离HIS适配',source_receipt='QA-RECEIPT-'+suffix,version='QA-BATCH-'+suffix,rows=[source,source2])
        # System administrator alone must not acquire authority to import prices.
        check('IT administrator cannot import catalogue',denied(lambda:cmd('catalog.import_preview',{})))
        switch(f['editor'])
        with patch.object(C,'provider',return_value=None):check('missing HIS adapter blocks import honestly',denied(lambda:cmd('catalog.import_preview',{})))
        with patch.object(C,'provider',return_value=lambda **_:payload):
            prepared=cmd('catalog.import_preview',{});created['sync']=prepared['name']
            check('preview writes no catalogue items',not frappe.db.exists(S.RECORD,{'kind':'CatalogItem','title':['like','QA-CATALOG-'+suffix+'%']}))
            check('invalid native unit isolated',prepared['content']['counts']['Failed']==1)
            with patch.object(C,'provider',return_value=lambda **_:dict(payload,version=payload['version']+'-changed')):
                check('changed source receipt requires new preview',denied(lambda:cmd('catalog.import_confirm',dict(fresh(prepared['name']),confirmed=True))))
            imported=cmd('catalog.import_confirm',dict(fresh(prepared['name']),confirmed=True))
            check('partial success retained',imported['status']=='Partial' and imported['content']['counts']['Completed']==1 and imported['content']['counts']['Failed']==1)
            cat=next(r['record'] for r in imported['content']['rows'] if r['status']=='Completed');created['catalog']=cat
            duplicate=cmd('catalog.import_preview',{})
            check('source code and version deduplicated',duplicate['content']['counts']['Duplicate']==1)
            cmd('catalog.import_confirm',dict(fresh(duplicate['name']),confirmed=True))
            check('duplicate import creates no new catalogue item',frappe.db.count(S.RECORD,{'kind':'CatalogItem','title':['like','QA-CATALOG-'+suffix+'%']})==1)
        value=dict(category='Rehab',therapy_type=f['therapy_type'],catalog_record=cat,source_unit=f['unit'],units_per_charge='1',department='',valid_from=effective,valid_to='',reason='【演示】原始实际量等于目录收费单位')
        request=str(uuid4());draft=cmd('catalog.mapping_save',value,request);created['mapping']=draft['name']
        check('same request returns original mapping',cmd('catalog.mapping_save',value,request)['name']==draft['name'])
        check('stale draft version rejected',denied(lambda:cmd('catalog.mapping_save',dict(value,name=draft['name'],expected_modified='2000-01-01 00:00:00'))))
        check('draft does not participate in fee calculation',denied(lambda:C.resolve_mapping(company,f['therapy_type'],effective,'1',f['unit'])))
        check('unit mismatch blocked',denied(lambda:C.preview('catalog.quantity',dict(name=draft['name'],amount='1',unit='错误单位'))))
        quote=C.preview('catalog.quantity',dict(name=draft['name'],amount='2',unit=f['unit']))
        check('trial exactly prices actual quantity',quote['quote']['amount']=='120.00' and quote['writes_performed'] is False)
        check('author cannot appoint self reviewer',denied(lambda:cmd('catalog.mapping_submit',dict(fresh(draft['name']),reviewer=f['editor']))))
        cmd('catalog.mapping_submit',dict(fresh(draft['name']),reviewer=f['reviewer']))
        check('submitted mapping cannot be edited',denied(lambda:cmd('catalog.mapping_save',dict(value,**fresh(draft['name'])))))
        switch(f['reviewer'])
        cmd('catalog.mapping_review',dict(fresh(draft['name']),decision='return',reason='【演示】补充数量依据',confirmed=True))
        switch(f['editor'])
        cmd('catalog.mapping_save',dict(value,**fresh(draft['name']),reason='【演示】补充已核对实际量来源'))
        cmd('catalog.mapping_submit',dict(fresh(draft['name']),reviewer=f['reviewer']))
        switch(f['reviewer'])
        approved=cmd('catalog.mapping_review',dict(fresh(draft['name']),decision='approve',reason='【演示】独立核对目录和实际量',confirmed=True))
        check('future version published without early effect',approved['status']=='Published' and not approved['effective_now'])
        check('future version cannot price earlier service',denied(lambda:C.resolve_mapping(company,f['therapy_type'],str(current),'1',f['unit'])))
        price=C.resolve_mapping(company,f['therapy_type'],effective,'2',f['unit'])
        check('fee quote seals original catalogue and mapping',price['mapping']==draft['name'] and price['catalog_record']==cat and price['amount']=='120.00' and price['digest'])
        switch(f['editor'])
        conflicting=cmd('catalog.mapping_save',value)
        cmd('catalog.mapping_submit',dict(fresh(conflicting['name']),reviewer=f['reviewer']))
        switch(f['reviewer'])
        check('overlapping independent mapping blocked',denied(lambda:cmd('catalog.mapping_review',dict(fresh(conflicting['name']),decision='approve',reason='【演示】冲突应阻断',confirmed=True))))
        switch(f['editor'])
        tcm=cmd('catalog.mapping_save',dict(value,category='TCM',previous=draft['name'],valid_from=str(current+timedelta(hours=3))))
        cmd('catalog.mapping_submit',dict(fresh(tcm['name']),reviewer=f['reviewer'],clinical_reviewer=f['clinical']))
        switch(f['reviewer'])
        check('TCM requires separate clinical review',denied(lambda:cmd('catalog.mapping_review',dict(fresh(tcm['name']),decision='approve',reason='【演示】尚缺临床审核',confirmed=True))))
        switch(f['clinical'])
        cmd('catalog.mapping_clinical_review',dict(fresh(tcm['name']),decision='approve',reason='【演示】核对实际记录及计价单位',confirmed=True))
        switch(f['reviewer'])
        cmd('catalog.mapping_review',dict(fresh(tcm['name']),decision='approve',reason='【演示】专业和收费审核独立完成',confirmed=True))
        original=C.resolve_mapping(company,f['therapy_type'],effective,'2',f['unit'])
        check('new version preserves prior service quote',original==price)
        check('next effective version selected',C.resolve_mapping(company,f['therapy_type'],str(current+timedelta(hours=4)),'2',f['unit'])['mapping']==tcm['name'])
        switch(f['editor'])
        finite=cmd('catalog.mapping_save',dict(value,previous=tcm['name'],valid_from=str(current+timedelta(hours=5)),valid_to=str(current+timedelta(hours=6))))
        cmd('catalog.mapping_submit',dict(fresh(finite['name']),reviewer=f['reviewer']))
        switch(f['reviewer'])
        cmd('catalog.mapping_review',dict(fresh(finite['name']),decision='approve',reason='【演示】独立核对有结束时间的新版本',confirmed=True))
        check('expired successor does not resurrect prior mapping',denied(lambda:C.resolve_mapping(company,f['therapy_type'],str(current+timedelta(hours=7)),'2',f['unit'])))
        switch(f['editor'])
        later=cmd('catalog.mapping_save',dict(value,previous=finite['name'],valid_from=str(current+timedelta(hours=8))))
        cmd('catalog.mapping_submit',dict(fresh(later['name']),reviewer=f['reviewer']))
        switch(f['reviewer'])
        cmd('catalog.mapping_review',dict(fresh(later['name']),decision='approve',reason='【演示】续用已核对目录',confirmed=True))
        switch(f['editor'])
        changed_source=dict(source,source_version='QA-V2-'+suffix,rate='75.00',effective_from=str(current+timedelta(hours=9)))
        changed_payload=dict(payload,version='QA-BATCH-V2-'+suffix,rows=[changed_source])
        with patch.object(C,'provider',return_value=lambda **_:changed_payload):
            delta=cmd('catalog.import_preview',{})
            check('authority increment lists affected published mappings',any(r['name']==later['name'] for r in delta['content']['impacts']))
            update=cmd('catalog.import_confirm',dict(fresh(delta['name']),confirmed=True))
            next_cat=next(r['record'] for r in update['content']['rows'] if r['status']=='Completed')
        check('future authority version does not change earlier quote',C.resolve_mapping(company,f['therapy_type'],str(current+timedelta(hours=8,minutes=30)),'2',f['unit'])['amount']=='120.00')
        check('new authority blocks stale mapping after source effective time',denied(lambda:C.resolve_mapping(company,f['therapy_type'],str(current+timedelta(hours=10)),'2',f['unit'])))
        check('authority increment preserves historical frozen quote',C.resolve_mapping(company,f['therapy_type'],effective,'2',f['unit'])==price)
        remapped=cmd('catalog.mapping_save',dict(value,previous=later['name'],catalog_record=next_cat,valid_from=str(current+timedelta(hours=10))))
        cmd('catalog.mapping_submit',dict(fresh(remapped['name']),reviewer=f['reviewer']))
        switch(f['reviewer'])
        cmd('catalog.mapping_review',dict(fresh(remapped['name']),decision='approve',reason='【演示】重新独立核对新增权威目录版本',confirmed=True))
        check('reviewed new catalogue prices only its effective service range',C.resolve_mapping(company,f['therapy_type'],str(current+timedelta(hours=11)),'2',f['unit'])['amount']=='150.00')
        check('audit history retains return and approvals',len(C.detail(draft['name'])['events'])>=6)
        return dict(checks=checks,count=len(checks),created=created)
    finally:switch(initial)
