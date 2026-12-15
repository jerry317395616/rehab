"""Current episode permissions and frozen assessment facts for staff comparisons."""
import frappe
from frappe.utils import now_datetime,get_system_timezone
from rehab import assessment_api as A
from rehab.assessment_history_rules import record,episode_filters,chronological,approved_comparisons
from rehab.protocol_permissions import fields_allowed
from rehab.protocol_api import checked
from rehab.patient_portal_rules import canonical

TASK_FIELDS={'patient','company','department','patient_name','template_name_snapshot','assessment_template','template_description','template_digest','score_algorithm','scale_min','scale_max','stage','status','docstatus','submitted_at','submitted_by','assessed_at','inpatient_record','patient_encounter','care_setting','total_score','responses','conclusion','recommendations'}
EPISODE_FIELDS={'Inpatient Record':{'patient','company','status','admitted_datetime','discharge_datetime'},'Patient Encounter':{'patient','company','encounter_date'}}

def access():
    A._require_access()
    if not fields_allowed(A.TASK,TASK_FIELDS):A._deny('当前账号缺少完整评估版本、实际时间或评分字段权限。')
    if frappe.session.user!='Administrator':
        meta=frappe.get_meta(A.TASK);levels=set(meta.get_permlevel_access(permission_type='read',user=frappe.session.user));child=frappe.get_meta('Rehab Assessment Score')
        if any(child.get_field(k).permlevel not in levels for k in A.SCORE_FIELDS if k not in ('idx','allowed_scores_json')):A._deny('当前账号缺少完整评分字段权限。')

def episode(doc,mode=None):
    from rehab.patient_portal_rules import assessment_episode
    from rehab.insurance_current import current_sources,read_doc,source_visible
    value=checked(assessment_episode,doc);dt='Inpatient Record' if value['kind']=='Inpatient' else 'Patient Encounter'
    name=value['inpatient_record'] or value['patient_encounter']
    if not name:return None
    if not fields_allowed(dt,EPISODE_FIELDS[dt]) or not A._visible_link(dt,name):A._deny('当前账号不能核对评估关联就诊及其实际时间。')
    with current_sources():
        if not source_visible(dt,name):A._deny('评估关联就诊的当前权限已变化。')
        native=read_doc(dt,name)
    if mode and not native.has_permission(mode):A._deny('当前账号缺少关联就诊的打印权限。')
    return native

def read(name,complete=True,mode=None,clock=None):
    access();doc=A._read_task(name)
    if mode and not doc.has_permission(mode):A._deny('当前账号缺少此评估的打印权限。')
    native=episode(doc,mode)
    from rehab.assessment_context import permits_reassessment
    value,snapshot=checked(record,doc,native,clock or now_datetime(),complete=complete,verify_reassessment=permits_reassessment)
    if native:
        facts={k:str(native.get(k)) if native.get(k) is not None else None for k in sorted(EPISODE_FIELDS[native.doctype]|{'name','modified','docstatus'})}
        from rehab.assessment_rules import digest
        value['episode_source']=dict(doctype=native.doctype,name=native.name,modified=str(native.modified) if native.modified else None,digest=digest(facts))
    else:value['episode_source']=None
    return doc,value,snapshot,native

def history(name,scope='episode',detail='full',version='all'):
    if detail not in ('full','summary'):frappe.throw('历史记录读取方式无效。')
    if version not in ('all','current'):frappe.throw('量表版本范围无效。')
    clock=now_datetime();source,anchor,_,_=read(name,complete=False,clock=clock)
    filters=dict(patient=source.patient,company=source.company,assessment_template=source.assessment_template,status='Completed',docstatus=1,**checked(episode_filters,source,scope))
    if version=='current':filters['template_digest']=source.template_digest
    rows=frappe.get_list(A.TASK,filters=filters,fields=['name'],order_by='submitted_at asc,name asc',limit_page_length=501)
    if len(rows)>500:frappe.throw('历史记录超过500份，请缩小期间或就诊范围后查看。')
    groups={};definitions={};budget=0
    for candidate in rows:
        # A document-level permission can be narrower than the list predicate.
        doc,value,snapshot,_=read(candidate.name,clock=clock)
        key=value['template_digest']
        if key not in groups:
            groups[key]=dict(template_digest=key,current=key==source.template_digest,company=source.company,records=[],parameters=[{k:p[k] for k in ('idx','parameter','description','minimum_score','maximum_score')} for p in snapshot['parameters']]);budget+=len(canonical(groups[key]).encode('utf-8'))
            definitions[key]=snapshot
        group=groups[key]
        if detail=='summary':value={k:v for k,v in value.items() if k not in ('responses','conclusion','recommendations')}
        else:value.update(inpatient_record=doc.get('inpatient_record'),patient_encounter=doc.get('patient_encounter'))
        budget+=len(canonical(value).encode('utf-8'))
        if budget>8*1024*1024:frappe.throw('完整比较内容超过8MiB，请选择当前量表版本或单次就诊；原始明细仍可逐条查看。')
        group['records'].append(value)
    for group in groups.values():group['records']=chronological(group['records'])
    known=anchor['episode']['kind']!='Unlinked'
    converted=approved_comparisons([row for group in groups.values() for row in group["records"]], definitions)
    return dict(groups=list(groups.values()),approved_differences=converted,scope=scope,version=version,timezone=get_system_timezone(),scope_label='本次明确关联就诊' if known and scope=='episode' else '未关联就诊，仅本条评估' if scope=='episode' else '该患者在本机构全部已授权就诊及未关联记录',notice='按实际评估时间排列。普通分差来自同次就诊的同版记录；已审核的跨版总分换算单独标示。')
