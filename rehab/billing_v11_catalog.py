"""V11 authoritative charge catalogue import and independently approved mappings."""
import json
import re
import frappe
from frappe.utils import now_datetime
from rehab import billing_v11_store as S
from rehab import billing_v11_catalog_rules as R
from rehab.assessment_rules import digest
from rehab.protocol_api import version

ACTIONS={'catalog.import_preview','catalog.import_confirm','catalog.mapping_save','catalog.mapping_submit',
         'catalog.mapping_review','catalog.mapping_clinical_review','catalog.mapping_discard'}


def checked(fn,*args):
    try:return fn(*args)
    except ValueError as error:frappe.throw(str(error))


def lock(company):
    S.policy.require('read',company)
    frappe.db.sql('select name from tabCompany where name=%s for update',(company,))


def scope(capability,company,department='',user=None):
    S.policy.require(capability,company,department,user=user)
    if not department:S.policy.require_global_scope(capability,company,user=user)
    return True


def can_scope(capability,company,department='',user=None):
    return bool(S.V.quietly(lambda:scope(capability,company,department,user)))


def internal_docs(company,kinds):
    """Non-disclosing version selection; never return these docs to callers."""
    S.policy.require('read',company)
    names=frappe.get_all(S.RECORD,filters={'company':company,'kind':['in',kinds]},pluck='name',order_by='creation,name',limit_page_length=5001)
    if len(names)>5000:frappe.throw('目录记录过多，请归档查询范围后办理。')
    return [frappe.get_doc(S.RECORD,name) for name in names]


def all_docs(company,kinds):
    return [doc for item in internal_docs(company,kinds) if (doc:=S.V.quietly(lambda:S.read(item.name)))]


def provider(company=None):
    from rehab.demo_catalog import provider as demo_provider
    try:demo=demo_provider(company)
    except ValueError as error:frappe.throw(str(error))
    if demo:return demo
    paths=frappe.get_hooks('rehab_billing_catalog_provider') or []
    if len(paths)>1:frappe.throw('收费目录适配来源不唯一，请核对配置。')
    return frappe.get_attr(paths[0]) if paths else None


def row_source(row,active=True):
    item=S.policy.native('Item',row['native_item'],{'disabled','is_sales_item'})
    if active and (item.disabled or not item.is_sales_item):frappe.throw('原生收费项目已停用或不可收费。')
    S.policy.native('UOM',row['uom']);S.policy.native('Currency',row['currency'])


def fetch_delta(company):
    S.policy.require('catalog',company)
    adapter=provider(company)
    if not adapter:frappe.throw('HIS收费目录接口未接通，请先在接口与数据配置已验证的目录适配。')
    # Only installed server code supplies prices; browser requests cannot inject source rows.
    try:response=adapter(company=company)
    except ValueError as error:frappe.throw(str(error))
    if not isinstance(response,dict):frappe.throw('目录适配未返回可验证来源。')
    source={key:checked(R.text,response.get(key),label,200) for key,label in
            [('source_system','来源系统'),('source_receipt','来源回执'),('version','目录批次版本')]}
    source['received_at']=str(now_datetime())
    if response.get('source_hash'):
        if not isinstance(response['source_hash'],str) or not re.fullmatch('[a-f0-9]{64}',response['source_hash']):frappe.throw('目录来源摘要格式无效。')
        source['source_hash']=response['source_hash']
    old={}
    for doc in internal_docs(company,['CatalogItem']):
        row=S.value(doc)['row'];old[(row['code'],row['source_version'])]=row
    empty=response.get('no_changes') is True and response.get('rows')==[]
    items=[] if empty else checked(R.classify_import,response.get('rows'),old)
    source['mode']='Demonstration' if response.get('mode')=='Demonstration' else 'Hospital'
    for item in items:
        if item['status'] not in ('Ready','Duplicate'):continue
        try:row_source(item['row'],item['status']=='Ready' and not item['row']['disabled'])
        except frappe.ValidationError as error:item.update(status='Failed',reason=str(error))
        except frappe.PermissionError:item.update(status='Failed',reason='缺少该行原生项目、单位或币种权限。')
        if item['status']=='Failed':
            item['code']=item['row']['code'];item.pop('row')
    seal=[source['source_system'],source['source_receipt'],source['version'],response.get('rows')]
    if source.get('source_hash'):seal.append(source['source_hash'])
    body=dict(source=source,rows=items,source_digest=digest(seal))
    source_refs=set()
    for item in items:
        if item['status'] not in ('Ready','Duplicate'):continue
        row=item['row'];source_refs.update([('Item',row['native_item']),('UOM',row['uom']),('Currency',row['currency'])])
    body['source_refs']=[dict(doctype=dt,name=name) for dt,name in sorted(source_refs)]
    body['counts']={key:sum(item['status']==key for item in items) for key in ('Ready','Failed','Duplicate')}
    body['no_changes']=empty
    changed={item['row']['code']:item['row'] for item in items if item['status']=='Ready'}
    body['impacts']=[]
    for mapping in all_docs(company,['Mapping']):
        value=S.value(mapping)
        if mapping.status=='Published' and value['code'] in changed:
            new=changed[value['code']]
            body['impacts'].append(dict(name=mapping.name,therapy_type=value['therapy_type'],code=value['code'],
                previous_catalog=value['catalog_version'],next_catalog=new['source_version'],effective_from=new['effective_from'],
                reason='HIS目录停用，后续选择受阻' if new['disabled'] else '新目录版本生效后须重新审核映射',
                history='已入账费用和历史映射不重算'))
    return body


def catalog(name,active_at=None):
    doc=S.read(name,kind='CatalogItem');body=S.value(doc);row=body['row'];row_source(row,active_at is not None)
    if active_at is not None:
        at=checked(R.time,active_at)
        if row['disabled'] or checked(R.time,row['effective_from'])>at or row['effective_to'] and checked(R.time,row['effective_to'])<=at:
            frappe.throw('所选收费目录版本在本次业务时点未生效或已停用。')
        # New effective source versions prevent use of stale/disabled authority.
        for other in internal_docs(doc.company,['CatalogItem']):
            current=S.value(other)['row']
            if current['code']==row['code'] and other.name!=doc.name and checked(R.time,current['effective_from'])<=at and (checked(R.time,current['effective_from']),str(other.creation))>(checked(R.time,row['effective_from']),str(doc.creation)):
                frappe.throw('HIS收费目录已有更新版本，请核对项目映射。')
    return doc,row


def mapping_value(data,company):
    item=checked(R.text,data.get('therapy_type'),'康复项目')
    therapy=S.policy.native('Therapy Type',item,{'item','disabled','is_billable'})
    if therapy.disabled or not therapy.is_billable:frappe.throw('请选择有效可计费的康复项目。')
    cat,row=catalog(data.get('catalog_record'))
    if cat.company!=company:frappe.throw('收费目录与本映射机构不一致。')
    if row['native_item']!=therapy.item:
        from rehab.charge_binding import assert_current_mapping
        assert_current_mapping(company,therapy.name,row['native_item'],data.get('valid_from'))
    category=data.get('category')
    if category not in ('Rehab','TCM'):frappe.throw('请选择康复或中医映射。')
    department=data.get('department') or ''
    scope('catalog',company,department)
    source_unit=checked(R.text,data.get('source_unit'),'实际量单位',40)
    S.policy.native('UOM',source_unit)
    valid_from=str(checked(R.time,data.get('valid_from')))
    valid_to=str(checked(R.time,data['valid_to'])) if data.get('valid_to') else ''
    if valid_to and checked(R.time,valid_to)<=checked(R.time,valid_from):frappe.throw('生效结束须晚于开始。')
    if data.get('disabled') not in (None,False,True,0,1):frappe.throw('映射停用标识无效。')
    result=dict(therapy_type=item,category=category,catalog_record=cat.name,catalog_digest=cat.content_digest,
        code=row['code'],label=row['label'],catalog_version=row['source_version'],price=row['rate'],currency=row['currency'],billing_unit=row['uom'],
        source_unit=source_unit,units_per_charge=str(checked(R.decimal,data.get('units_per_charge'),'每计费单位对应实际量')),
        department=department,valid_from=valid_from,valid_to=valid_to,disabled=bool(data.get('disabled')),
        reason=checked(R.text,data.get('reason'),'变更依据',4000),
        source_refs=[dict(doctype='Therapy Type',name=item),dict(doctype='Item',name=row['native_item']),
            dict(doctype=S.RECORD,name=cat.name),dict(doctype='UOM',name=source_unit),dict(doctype='Currency',name=row['currency'])])
    return result


def can_clinical(company,user=None,department=''):
    return can_scope('catalog_clinical',company,department,user=user) and bool(S.roles(user)&{'Rehab Physician','Rehab Clinical Reviewer'})


def public(doc):
    value=S.public(doc);body=S.value(doc)
    if doc.kind=='Mapping':
        if body.get('clinical_reviewer'):value['content']['clinical_reviewer_name']=frappe.db.get_value('User',body['clinical_reviewer'],'full_name') or '姓名未登记'
        for key in ('clinical_review','price_review'):
            if body.get(key):value['content'][key]=dict(body[key],actor_name=frappe.db.get_value('User',body[key]['actor'],'full_name') or '姓名未登记')
        value['can_edit']=can_scope('catalog',doc.company,doc.department or '') and doc.status in ('Draft','Returned') and doc.author==frappe.session.user
        value['can_review']=doc.status=='Pending Review' and doc.reviewer==frappe.session.user and doc.author!=frappe.session.user and can_scope('catalog_review',doc.company,doc.department or '')
        value['can_clinical_review']=doc.status=='Pending Review' and body.get('clinical_reviewer')==frappe.session.user and doc.author!=frappe.session.user and can_clinical(doc.company,department=doc.department or '')
        value['effective_now']=doc.status=='Published' and R.effective(body,str(now_datetime())) and not body.get('disabled')
        if doc.status=='Published':
            at=now_datetime()
            value['effective_status']='Scheduled' if R.time(body['valid_from'])>at else 'Suspended' if body.get('disabled') or body.get('valid_to') and R.time(body['valid_to'])<=at else 'Effective'
            names=frappe.get_all(S.RECORD,filters={'root_record':doc.root_record,'kind':'Mapping','status':'Published'},pluck='name',limit_page_length=1001)
            if len(names)>1000:frappe.throw('本映射历史版本过多，请按原编号审计。')
            if any((other:=frappe.get_doc(S.RECORD,name)).revision>doc.revision and R.time(S.value(other)['valid_from'])<=at for name in names):value['effective_status']='Superseded'
            value['effective_now']=value['effective_status']=='Effective'
    return value


def queue(filters,page):
    company=filters.get('company') or '';S.policy.require('read',company)
    if not company:return dict(rows=[],total=0,page=page,has_more=False,connected=bool(provider()))
    tab=filters.get('tab','catalog')
    kinds=['CatalogItem'] if tab=='catalog' else ['CatalogSync'] if tab=='sync' else ['Mapping']
    therapy_type=checked(R.text,filters['therapy_type'],'康复项目') if kinds==['Mapping'] and filters.get('therapy_type') else ''
    if therapy_type:
        S.policy.native('Therapy Type',therapy_type)
    docs=internal_docs(company,kinds)
    rows=[];term=str(filters.get('search') or '').casefold();latest={}
    if tab=='catalog':
        at=checked(R.time,filters.get('effective_on') or str(now_datetime()));latest={}
        for doc in docs:
            row=S.value(doc)['row']
            if R.time(row['effective_from'])>at:continue
            previous=latest.get(row['code'])
            if not previous or (R.time(row['effective_from']),str(doc.creation))>(R.time(S.value(previous)['row']['effective_from']),str(previous.creation)):latest[row['code']]=doc
        if filters.get('version_scope','current')=='current':docs=list(latest.values())
    for doc in reversed(docs):
        body=S.value(doc)
        if tab in ('rehab','tcm') and body.get('category')!=('TCM' if tab=='tcm' else 'Rehab'):continue
        if therapy_type and body.get('therapy_type')!=therapy_type:continue
        if filters.get('status') and doc.status!=filters['status']:continue
        if not filters.get('status') and doc.status=='Cancelled':continue
        if term and term not in (doc.title+' '+json.dumps(body,ensure_ascii=False)).casefold():continue
        doc=S.V.quietly(lambda:S.read(doc.name))
        if not doc:continue
        row=public(doc)
        if doc.kind=='CatalogItem':
            original=body['row'];at=checked(R.time,filters.get('effective_on') or str(now_datetime()))
            row['effective_status']='Scheduled' if R.time(original['effective_from'])>at else 'Superseded' if latest.get(original['code']) and latest[original['code']].name!=doc.name else 'Suspended' if original['disabled'] or original['effective_to'] and R.time(original['effective_to'])<=at else 'Effective'
        rows.append(row)
    from rehab.demo_catalog import settings as demo_settings,SYSTEM as demo_label
    try:demo=bool(demo_settings(company))
    except ValueError as error:frappe.throw(str(error))
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=page*20<len(rows),connected=bool(provider(company)),server_now=str(now_datetime()),
        source_mode='Demonstration' if demo else 'Hospital',source_label=demo_label if demo else '医院HIS收费目录',
        can_manage=S.policy.can('catalog',company),can_review=S.policy.can('catalog_review',company))


def detail(name):
    doc=S.read(name)
    if doc.kind not in ('Mapping','CatalogItem','CatalogSync'):frappe.throw('收费目录记录类别无效。')
    result=dict(record=public(doc),events=S.history(doc))
    labels={'Created':'创建记录','Saved':'保存修改','MappingSubmitted':'提交独立审核','MappingReturned':'退回修改',
        'MappingClinicalApproved':'中医专业审核通过','MappingPublished':'收费审核通过并发布',
        'MappingDiscarded':'作废未发布映射','CatalogImported':'完成目录增量导入'}
    for event in result['events']:event['action_label']=labels.get(event.get('action'),event.get('action_label') or event.get('action'))
    if doc.kind=='Mapping':
        cat,row=catalog(S.value(doc)['catalog_record']);result['catalog']=S.public(cat)
        result['versions']=[public(d) for d in all_docs(doc.company,['Mapping']) if d.root_record==doc.root_record]
        result['references']=references(doc)
    return result


def references(doc):
    # Reference disclosure repeats each fee's current source/department permissions.
    rows=[]
    names=frappe.get_all(S.RECORD,filters={'company':doc.company,'kind':'Fee'},pluck='name',limit_page_length=2001)
    if len(names)>2000:return dict(rows=[],limited=True,notice='费用引用超过在线完整范围，请按原映射申请授权审计。')
    for name in names:
        fee=S.V.quietly(lambda:S.read(name))
        if not fee:continue
        value=S.value(fee);mapping=value.get('mapping') or {}
        if isinstance(mapping,dict) and mapping.get('mapping')==doc.name:
            rows.append(dict(name=fee.name,status=fee.status,patient_name=S.public(fee).get('patient_name'),
                task=value.get('task') or fee.source_name,patient=fee.patient,encounter=fee.encounter_key,episode=fee.patient_episode))
    return dict(rows=rows,limited=False)


def options(company,kind,search='',selected='',therapy_type='',billable_only=False):
    S.policy.read_kind('Mapping',company)
    if kind=='catalog':
        item=S.policy.native('Therapy Type',therapy_type,{'item'}).item if therapy_type else None
        rows=[]
        for doc in all_docs(company,['CatalogItem']):
            row=S.value(doc)['row']
            if therapy_type and row['native_item']!=item:continue
            if doc.name==selected or search.casefold() in doc.title.casefold():
                rows.append(dict(**{k:v for k,v in row.items() if k!='label'},value=doc.name,
                    label=f"{row['code']} · {row['label']} · {row['source_version']}"))
        return rows
    dt={'therapy':'Therapy Type','unit':'UOM','department':'Medical Department'}.get(kind)
    if not dt:frappe.throw('目录来源类型无效。')
    criteria={'disabled':0,'is_billable':1} if kind=='therapy' and billable_only else {}
    rows=frappe.get_list(dt,fields=['name'],filters={**criteria,'name':['like','%'+search+'%']},order_by='name',limit_page_length=50)
    if selected and not any(r.name==selected for r in rows):
        rows.extend(frappe.get_list(dt,fields=['name'],filters={**criteria,'name':selected},limit_page_length=1))
    return [dict(value=r.name,label=r.name) for r in rows if S.V.quietly(lambda:S.policy.native(dt,r.name))]


def preview(action,data):
    if action=='catalog.options':
        return options(data['company'],data['kind'],data.get('search',''),data.get('selected',''),
            data.get('therapy_type',''),data.get('billable_only') is True)
    if action=='catalog.snapshot':
        doc,row=catalog(data['name'])
        return dict(record=S.public(doc),row=row)
    if action=='catalog.sync':return dict(connected=bool(provider(data['company'])),notice='来源目录价格通过版本化导入维护，价格不可在本页面修改。')
    if action=='catalog.quantity':
        value=mapping_value(data,data['company']) if not data.get('name') else S.value(S.read(data['name'],kind='Mapping'))
        _,row=catalog(value['catalog_record'])
        quote=checked(R.quantity,value,row,data.get('amount'),data.get('unit'))
        return dict(quote=quote,mapping=value,catalog=row,writes_performed=False,notice='本次试算仅验证规则，不生成执行、费用或HIS请求。')
    frappe.throw('收费目录预览无效。')


def command(action,data,request):
    company=data.get('company') or (S.read(data['name']).company if data.get('name') else '')
    if data.get('name') and S.read(data['name']).company!=company:frappe.throw('当前机构与原目录业务不一致。')
    lock(company)
    if action=='catalog.import_preview':
        body=fetch_delta(company)
        if body['no_changes']:
            return dict(no_changes=True,status='No Changes',content=body,message='没有新的目录变更，已保留原导入历史。'),[dict(kind='company',name=company)],{}
        title=('【演示】本地目录增量预览 ' if body['source']['mode']=='Demonstration' else 'HIS目录增量预览 ')+body['source']['version']
        doc=S.create('CatalogSync',title,body,company,status='Prepared')
    elif action=='catalog.import_confirm':
        doc=S.read(data['name'],True,'CatalogSync');S.policy.require('catalog',doc.company);version(doc,data.get('expected_modified'))
        if doc.status!='Prepared':frappe.throw('该目录批次已处理，请查看原回执。')
        if data.get('confirmed') is not True:frappe.throw('请核对新增、修改、停用及异常影响。')
        body=S.value(doc);current=fetch_delta(company)
        if current['source_digest']!=body['source_digest']:frappe.throw('HIS目录增量已变化，请重新预览后确认。')
        result=[]
        for item in body['rows']:
            entry=dict(item)
            if item['status']=='Ready':
                row=item['row'];key='catalog:'+digest([company,body['source']['source_system'],row['code'],row['source_version']])
                old=frappe.db.get_value(S.RECORD,{'identity_key':key},'name')
                if old:
                    previous=S.read(old,kind='CatalogItem')
                    if S.value(previous)['row']!=row:entry.update(status='Failed',reason='同一来源编码版本发生变化，已隔离。')
                    else:entry.update(status='Duplicate',record=old)
                else:
                    try:row_source(row,not row['disabled'])
                    except (frappe.ValidationError,frappe.PermissionError):entry.update(status='Failed',reason='原项目、单位或权限已变化，请重新核对。')
                    else:
                        cat=S.create('CatalogItem',row['code']+' '+row['label'],dict(row=row,source=body['source'],sync=doc.name,
                            source_refs=[dict(doctype='Item',name=row['native_item']),dict(doctype='UOM',name=row['uom']),dict(doctype='Currency',name=row['currency'])]),company,status='Published',identity_key=key)
                        entry.update(status='Completed',record=cat.name)
            result.append(entry)
        body['rows']=result;body['counts']={key:sum(item['status']==key for item in result) for key in ('Completed','Failed','Duplicate')}
        S.update(doc,body,'Partial' if body['counts']['Failed'] else 'Completed','CatalogImported')
    elif action=='catalog.mapping_save':
        S.policy.require('catalog',company,data.get('department',''));body=mapping_value(data,company)
        if data.get('name'):
            doc=S.read(data['name'],True,'Mapping')
            if doc.author!=frappe.session.user or doc.status not in ('Draft','Returned'):S.deny('只能编辑本人草稿或退回版本。')
            if body['department']!=(doc.department or ''):frappe.throw('请创建新范围的映射，不能改绑原科室。')
            if body['therapy_type']!=S.value(doc)['therapy_type']:frappe.throw('请为其他康复项目新建映射。')
            S.edit(doc,data.get('expected_modified'),body)
        else:
            prior=S.read(data['previous'],True,'Mapping') if data.get('previous') else None
            if prior and (S.value(prior)['therapy_type'],prior.department or '')!=(body['therapy_type'],body['department']):frappe.throw('下一版本不能改变原项目或科室范围。')
            doc=S.create('Mapping',body['therapy_type']+' 收费映射',body,company,previous=prior.name if prior else None,department=body['department'])
    elif action=='catalog.mapping_discard':
        doc=S.read(data['name'],True,'Mapping');scope('catalog',company,doc.department or '');version(doc,data.get('expected_modified'))
        if doc.author!=frappe.session.user or doc.status not in ('Draft','Returned'):S.deny('只能作废本人未发布的草稿或退回版本。')
        S.update(doc,S.value(doc),'Cancelled','MappingDiscarded')
    elif action=='catalog.mapping_submit':
        doc=S.read(data['name'],True,'Mapping');scope('catalog',company,doc.department or '');version(doc,data.get('expected_modified'))
        if doc.status not in ('Draft','Returned') or doc.author!=frappe.session.user:frappe.throw('请由原作者提交可编辑版本。')
        body=S.value(doc);doc.reviewer=S.policy.reviewer(data.get('reviewer'),'catalog_review',company,doc.department or '',doc.author)
        scope('catalog_review',company,doc.department or '',user=doc.reviewer)
        body['submitted_at']=str(now_datetime());body.pop('clinical_review',None);body.pop('price_review',None)
        if body['category']=='TCM':
            user=data.get('clinical_reviewer')
            if user in (None,'',doc.author,doc.reviewer) or not can_clinical(company,user,doc.department or ''):frappe.throw('中医映射须另指定具有临床专业资格及本机构科室权限的独立审核人。')
            body['clinical_reviewer']=user
        S.update(doc,body,'Pending Review','MappingSubmitted')
    elif action in ('catalog.mapping_review','catalog.mapping_clinical_review'):
        doc=S.read(data['name'],True,'Mapping');version(doc,data.get('expected_modified'));body=S.value(doc)
        clinical=action.endswith('clinical_review')
        permitted=body.get('clinical_reviewer')==frappe.session.user and can_clinical(company,department=doc.department or '') if clinical else doc.reviewer==frappe.session.user and can_scope('catalog_review',company,doc.department or '')
        if doc.status!='Pending Review' or doc.author==frappe.session.user or not permitted:S.deny('须由指定的独立专业审核人本人办理。')
        reason=checked(R.text,data.get('reason'),'本次审核依据',4000)
        if data.get('confirmed') is not True or data.get('decision') not in ('approve','return'):frappe.throw('请核对原业务并明确本次审核结论。')
        if data['decision']=='return':
            body['return_note']=reason;S.update(doc,body,'Returned','MappingReturned',reason)
        elif clinical:
            body['clinical_review']=dict(actor=frappe.session.user,at=str(now_datetime()),reason=reason)
            S.update(doc,body,'Pending Review','MappingClinicalApproved',reason)
        else:
            if body['category']=='TCM' and not body.get('clinical_review'):frappe.throw('中医实际量及单位须先通过独立临床审核。')
            catalog(body['catalog_record'],None if body.get('disabled') else body['valid_from'])
            if checked(R.time,body['valid_from'])<now_datetime():frappe.throw('不能追溯生效，请退回后设定新的生效时间。')
            # Check all overlapping scopes under the company lock, including rows
            # the reviewer cannot otherwise inspect. Do not expose their content.
            names=frappe.get_all(S.RECORD,filters={'company':company,'kind':'Mapping','status':'Published'},pluck='name',limit_page_length=5001)
            if len(names)>5000:frappe.throw('映射版本过多，须先核对完整生效范围。')
            for name in names:
                other=frappe.get_doc(S.RECORD,name)
                old=S.value(other)
                if other.name==doc.name or other.status!='Published' or old['therapy_type']!=body['therapy_type']:continue
                if other.root_record==doc.root_record:
                    if checked(R.time,old['valid_from'])>=checked(R.time,body['valid_from']):frappe.throw('新版本生效时间必须晚于已有版本。')
                elif R.overlaps(old,body):frappe.throw('相同项目及适用范围已有重叠的收费映射，请在原版本上创建下一版。')
            body['price_review']=dict(actor=frappe.session.user,at=str(now_datetime()),reason=reason)
            S.update(doc,body,'Published','MappingPublished',reason)
    else:frappe.throw('收费目录操作无效。')
    return public(S.read(doc.name)),S.refs_for(doc),{}


def resolve_mapping(company,therapy_type,service_on,quantity,unit,mapping_name='',department=''):
    S.policy.require('read',company,department)
    candidates=[]
    for doc in internal_docs(company,['Mapping']):
        body=S.value(doc)
        if doc.status=='Published' and body['therapy_type']==therapy_type and (not body['department'] or body['department']==department) and R.time(body['valid_from'])<=R.time(service_on):candidates.append(doc)
    roots={}
    for doc in candidates:
        old=roots.get(doc.root_record)
        if not old or (R.time(S.value(doc)['valid_from']),doc.revision)>(R.time(S.value(old)['valid_from']),old.revision):roots[doc.root_record]=doc
    # Pick each lineage's newest started version before checking its end. An
    # expired successor must never resurrect an older, open-ended mapping.
    candidates=[doc for doc in roots.values() if R.effective(S.value(doc),service_on)]
    if len(candidates)!=1:frappe.throw('缺少唯一的已审核生效收费映射，请核对收费目录。')
    doc=S.read(candidates[0].name,kind='Mapping');body=S.value(doc)
    if body.get('disabled') or not R.effective(body,service_on) or mapping_name and mapping_name!=doc.name:frappe.throw('收费映射已停用、到期或版本已变化，请重新核对。')
    cat,row=catalog(body['catalog_record'],service_on)
    if cat.content_digest!=body['catalog_digest']:frappe.throw('收费目录摘要发生变化。')
    result=dict(mapping=doc.name,modified=str(doc.modified),catalog_record=cat.name,catalog_version=row['source_version'],
                code=row['code'],name=row['label'],native_item=row['native_item'],**checked(R.quantity,body,row,quantity,unit))
    result['digest']=digest(result)
    return result
