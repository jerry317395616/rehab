"""Patient MPI: identity grouping without rewriting historical patient references."""
from rehab.function_access import business_whitelist
import frappe
from frappe.utils import now_datetime
from rehab import patient_center_api as pc
from rehab.permissions import is_manager
from rehab.protocol_api import checked,request_key
from rehab.patient_portal_rules import text,digest
from rehab.screening_api import atomic
from rehab.patient_mpi_models import operation
from rehab.patient_mpi_rules import review_error

IDENTITY='Rehab MPI Identity';REQUEST='Rehab MPI Merge Request';EVENT='Rehab MPI Event';MAX=500
PUBLIC=('name','action_type','original_parent','source_identity','target_identity','source_patient','target_patient','status','evidence','requested_by','requested_at','reviewed_by','reviewed_at','review_note','modified')


def require_manager():
    pc.access()
    if not is_manager():frappe.throw('仅患者身份管理岗位可申请或复核患者合并。',frappe.PermissionError)


def save(doc,action):
    with operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def ensure_identity(patient):
    """Internal only: called after a native Patient insert or guarded backfill."""
    name=frappe.db.get_value(IDENTITY,{'patient':patient},'name')
    if name:return name
    if not frappe.db.exists('Patient',patient):frappe.throw('患者档案不存在。')
    return save(frappe.get_doc(dict(doctype=IDENTITY,patient=patient,status='Active')),'enroll').name


def patient_created(doc,method=None):ensure_identity(doc.name)


def identity_for(patient):
    name=frappe.db.get_value(IDENTITY,{'patient':patient},'name')
    if not name:frappe.throw('该患者尚未建立主索引，请联系管理员核对。')
    return frappe.get_doc(IDENTITY,name)


def root(identity):
    seen=set();doc=identity
    while True:
        if doc.name in seen or len(seen)>=MAX:frappe.throw('患者主索引存在循环或关联过多，请联系管理员。')
        seen.add(doc.name)
        if not doc.merged_into:
            if doc.status!='Active':frappe.throw('患者主索引状态不一致，请联系管理员。')
            return doc
        if doc.status!='Merged' or not doc.merge_request or not doc.merged_at:frappe.throw('患者主索引合并记录不完整。')
        if not frappe.db.exists(IDENTITY,doc.merged_into):frappe.throw('患者主索引目标缺失。')
        doc=frappe.get_doc(IDENTITY,doc.merged_into)


def group(root_name,locking=False):
    """Traverse child pointers; locks are current reads while root locks are held."""
    rows=[];front=[root_name];seen=set()
    while front:
        current=[n for n in front if n not in seen]
        if not current:frappe.throw('患者主索引关联存在循环。')
        seen.update(current)
        if len(seen)>MAX:frappe.throw('关联患者档案过多，请联系管理员核对。')
        sql='select name,patient,status,merged_into,modified from `tabRehab MPI Identity` where name in %s order by name'+(' for update' if locking else '')
        found=frappe.db.sql(sql,(tuple(current),),as_dict=True)
        if len(found)!=len(current):frappe.throw('患者主索引存在缺失。')
        rows.extend(found)
        sql='select name from `tabRehab MPI Identity` where merged_into in %s order by name'+(' for update' if locking else '')
        front=[r.name for r in frappe.db.sql(sql,(tuple(current),),as_dict=True)]
        if any(n in seen for n in front):frappe.throw('患者主索引关联存在循环。')
    for row in rows:
        if row.name==root_name:
            if row.status!='Active' or row.merged_into:frappe.throw('患者主索引已变化，请重新核对。')
        elif row.status!='Merged' or not row.merged_into:frappe.throw('患者主索引关联状态不一致。')
    return rows


def authorized_group(root_name,locking=False):
    nodes=group(root_name,locking);patients=[]
    for node in sorted(nodes,key=lambda x:x.patient):
        person=pc.patient_doc(node.patient)
        if locking:
            person=frappe.get_doc('Patient',node.patient,for_update=True)
            if not person.has_permission('read'):frappe.throw('患者身份组超出当前授权范围。',frappe.PermissionError)
        patients.append((node,person))
    return patients


def fingerprint(members):
    return digest(sorted([dict(identity=n.name,parent=n.merged_into or '',status=n.status,identity_modified=str(n.modified),patient=p.name,patient_modified=str(p.modified),inpatient=p.get('inpatient_record') or '',portal_user=p.get('user_id') or '') for n,p in members],key=lambda r:r['identity']))


def live_admissions(members):
    # Conservative: a patient with any active admission pointer needs review.
    return [p.name for _,p in members if p.get('inpatient_record')]


def check_portals(left,right):
    users={p.get('user_id') for _,p in [*left,*right] if p.get('user_id')}
    if len(users)>1:frappe.throw('两个患者组存在不同的患者门户账号，请先由医院核对并处理账号授权。')
    if live_admissions(left) and live_admissions(right):frappe.throw('两个患者组均存在当前住院关联，请先由医院核对并处理在院冲突。')


def preview(source_patient,target_patient,lock=False):
    require_manager();source_patient=checked(text,source_patient,'原患者编号');target_patient=checked(text,target_patient,'目标患者编号')
    source_person=pc.patient_doc(source_patient);target_person=pc.patient_doc(target_patient)
    sr=root(identity_for(source_person.name));tr=root(identity_for(target_person.name))
    if sr.name==tr.name:frappe.throw('两份患者档案已属于同一主索引。')
    if lock:
        ids=tuple(sorted((sr.name,tr.name)))
        locked=frappe.db.sql('select name,status,merged_into from `tabRehab MPI Identity` where name in %s order by name for update',(ids,),as_dict=True)
        if len(locked)!=2 or any(x.status!='Active' or x.merged_into for x in locked):frappe.throw('主索引已变化，请重新核对。')
        sr=frappe.get_doc(IDENTITY,sr.name,for_update=True);tr=frappe.get_doc(IDENTITY,tr.name,for_update=True)
    left=authorized_group(sr.name,lock);right=authorized_group(tr.name,lock)
    check_portals(left,right)
    for _,p in [*left,*right]:preview_patient(p)
    return sr,tr,left,right


def patient_public(person):
    info={'patient':person.name,'patient_name':person.patient_name}
    for field in ('sex','dob'):
        if pc.fields_allowed('Patient',{field}):info[field]=str(person.get(field) or '')
    return info


def preview_patient(person):
    visits,_=pc.encounter_context(person,'all')
    # Review requires access to every native encounter; projected order-only
    # links do not grant authority over a hidden medical encounter.
    pe={'patient','company','medical_department','encounter_date','practitioner'}
    if not pc.allowed('Inpatient Record',pc.IP_FIELDS|{'docstatus'}) or not pc.allowed('Patient Encounter',pe|{'docstatus'}):
        frappe.throw('身份合并核对需要原生门诊和住院记录权限。',frappe.PermissionError)
    for dt,kind in [('Inpatient Record','Inpatient Record'),('Patient Encounter','Patient Encounter')]:
        raw=frappe.get_all(dt,filters={'patient':person.name,'docstatus':['!=',2]},pluck='name',limit_page_length=pc.MAX_CANDIDATES+1)
        if len(raw)>pc.MAX_CANDIDATES:frappe.throw('患者就诊记录过多，请缩小范围。')
        visible={v['name'] for v in visits if v['kind']==kind and v.get('source_access',True)}
        if set(raw)-visible:frappe.throw('患者存在超出当前权限的就诊记录，不能完成身份核对。',frappe.PermissionError)
    return {**patient_public(person),'encounters':[dict(name=v['name'],kind=v['kind'],starts_at=v.get('starts_at'),status=v.get('status')) for v in visits if v.get('source_access',True)]}


def preview_public(sr,tr,left,right):
    source=[preview_patient(p) for _,p in left];target=[preview_patient(p) for _,p in right]
    conflicts=[label for field,label in [('patient_name','姓名'),('sex','性别'),('dob','出生日期')]
        if len({str(p.get(field) or '').strip() for p in [*source,*target]}-{''})>1]
    return dict(source_identity=sr.name,target_identity=tr.name,
        source_primary=sr.patient,target_primary=tr.patient,source_patients=source,target_patients=target,
        conflicts=conflicts,notice='关联保留原患者、就诊、医嘱、疗程、费用和签署记录；不会自动修改基本信息或开放新权限。')


@business_whitelist(methods=['POST'])
def preview_merge(source_patient,target_patient):
    return preview_public(*preview(source_patient,target_patient))


@business_whitelist(methods=['POST'])
@atomic
def request_merge(source_patient,target_patient,evidence,request_id,confirmed=False):
    if confirmed not in (1,'1',True):frappe.throw('请确认已实际核对两份患者身份。')
    evidence=checked(text,evidence,'身份核对依据',2000);key=request_key('patient-mpi-merge',request_id)
    payload=digest([source_patient,target_patient,evidence]);old=frappe.db.get_value(REQUEST,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('同一请求编号不能用于不同患者。')
        return get_request(old.name)
    sr,tr,left,right=preview(source_patient,target_patient,lock=True)
    sp=next(p for _,p in left if p.name==sr.patient);tp=next(p for _,p in right if p.name==tr.patient)
    doc=save(frappe.get_doc(dict(doctype=REQUEST,action_type='Merge',source_identity=sr.name,target_identity=tr.name,source_patient=sr.patient,target_patient=tr.patient,
        source_version=str(sr.modified),target_version=str(tr.modified),source_patient_version=str(sp.modified),target_patient_version=str(tp.modified),
        source_group_digest=fingerprint(left),target_group_digest=fingerprint(right),status='Pending',evidence=evidence,requested_by=frappe.session.user,
        requested_at=now_datetime(),request_key=key,request_digest=payload)),'request')
    event(doc,'Requested',evidence)
    return get_request(doc.name)


def event(doc,action,reason):
    save(frappe.get_doc(dict(doctype=EVENT,merge_request=doc.name,source_identity=doc.source_identity,target_identity=doc.target_identity,
        actor=frappe.session.user,action=action,event_time=now_datetime(),reason=reason)),'event')


def read_request(name,lock=False):
    require_manager();name=checked(text,name,'合并申请')
    doc=frappe.get_doc(REQUEST,name,for_update=lock)
    pc.patient_doc(doc.source_patient);pc.patient_doc(doc.target_patient)
    return doc


@business_whitelist(methods=['POST'])
def get_request(name):
    doc=read_request(name)
    return dict(request={k:doc.get(k) for k in PUBLIC},can_review=bool(doc.status=='Pending' and doc.requested_by!=frappe.session.user))


@business_whitelist(methods=['POST'])
def list_pending():
    require_manager();names=frappe.get_all(REQUEST,filters={'status':'Pending'},pluck='name',order_by='requested_at desc,name desc',limit_page_length=MAX+1)
    if len(names)>MAX:frappe.throw('待复核申请过多，请先处理。')
    rows=[]
    for name in names:
        old=list(getattr(frappe.local,'message_log',[]) or [])
        try:rows.append(get_request(name)['request'])
        except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError):pass
        finally:frappe.local.message_log=old
    return dict(rows=rows)


@business_whitelist(methods=['POST'])
@atomic
def review_merge(name,expected_modified,action,reason,confirmed=False):
    if confirmed not in (1,'1',True):frappe.throw('请确认已独立核对患者身份与影响。')
    reason=checked(text,reason,'复核依据',2000);doc=read_request(name,lock=True)
    if str(doc.modified)!=str(expected_modified):frappe.throw('申请已变化，请刷新后复核。')
    error=review_error(doc.source_identity,doc.target_identity,doc.requested_by,frappe.session.user,action)
    if error:frappe.throw(error,frappe.PermissionError)
    if doc.status!='Pending':frappe.throw('该申请已经处理。')
    if action=='approve':
        sr,tr,left,right=(preview(doc.source_patient,doc.target_patient,lock=True) if doc.action_type=='Merge' else split_preview(doc.source_patient,lock=True))
        sp=next(p for _,p in left if p.name==sr.patient);tp=next(p for _,p in right if p.name==tr.patient)
        if (sr.name!=doc.source_identity or tr.name!=doc.target_identity or str(sr.modified)!=doc.source_version or str(tr.modified)!=doc.target_version or
            str(sp.modified)!=doc.source_patient_version or str(tp.modified)!=doc.target_patient_version or
            fingerprint(left)!=doc.source_group_digest or fingerprint(right)!=doc.target_group_digest or
            (doc.action_type=='Split' and sr.merged_into!=doc.original_parent)):
            frappe.throw('患者身份或关联已变化，请重新发起核对。')
        if doc.action_type=='Merge':
            sr.merged_into=tr.name;sr.status='Merged';sr.merged_at=now_datetime();sr.merge_request=doc.name;save(sr,'merge')
        else:
            sr.merged_into=None;sr.status='Active';sr.merged_at=None;sr.merge_request=None;save(sr,'split')
    doc.status='Approved' if action=='approve' else 'Rejected';doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime();doc.review_note=reason
    save(doc,'review');event(doc,doc.status,reason)
    return get_request(doc.name)


def safely_readable(patient):
    old=list(getattr(frappe.local,'message_log',[]) or [])
    try:return pc.patient_doc(patient)
    except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError):return None
    finally:frappe.local.message_log=old


@business_whitelist(methods=['POST'])
def get_identity(patient):
    pc.access();person=pc.patient_doc(patient);leaf=identity_for(person.name);main=root(leaf)
    main_person=safely_readable(main.patient)
    # Do not reveal that an inaccessible patient or alias exists.
    if not main_person:return dict(identity=leaf.name,primary_patient=person.name,members=[dict(**patient_public(person),identity=leaf.name,encounters=[])],can_manage=False,limited=True)
    members=[]
    for node in group(main.name):
        member=safely_readable(node.patient)
        if not member:continue
        visits,_=pc.encounter_context(member,'all')
        members.append(dict(**patient_public(member),identity=node.name,encounters=visits))
    members.sort(key=lambda x:(x['patient']!=main.patient,x['patient']))
    return dict(identity=main.name,primary_patient=main.patient,members=members,can_manage=bool(is_manager()),limited=False)


def protect_patient(doc,method=None,*args,**kwargs):
    if frappe.db.exists(IDENTITY,{'patient':doc.name}):
        frappe.throw('患者编号已用于主索引，不能直接删除或改名；请走身份核对与合并流程。',frappe.PermissionError)


@business_whitelist(methods=['POST'])
def find_duplicates(patient):
    require_manager();person=pc.patient_doc(patient)
    fields=['patient_name']+[f for f in ('sex','dob') if pc.fields_allowed('Patient',{f})]
    rows=frappe.get_list('Patient',filters={'patient_name':person.patient_name,'name':['!=',person.name]},fields=['name',*fields],order_by='name asc',limit_page_length=101)
    if len(rows)>100:frappe.throw('同名患者过多，请使用完整患者编号核对。')
    result=[]
    for row in rows:
        item=safely_readable(row.name)
        if item:result.append(patient_public(item))
    return dict(candidates=result,notice='仅按相同姓名提示，不能据此认定为同一患者。')


def split_preview(patient,lock=False):
    require_manager();person=pc.patient_doc(checked(text,patient,'拟拆分的原患者编号'))
    leaf=identity_for(person.name);main=root(leaf)
    if leaf.name==main.name:frappe.throw('所选患者是当前主档案，请选择需要拆出的原患者编号。')
    if lock:
        locked=frappe.db.sql('select name,status,merged_into from `tabRehab MPI Identity` where name in %s order by name for update',
            (tuple(sorted((leaf.name,main.name))),),as_dict=True)
        if len(locked)!=2:frappe.throw('患者主索引已变化，请重新核对。')
        by={x.name:x for x in locked}
        if by[main.name].status!='Active' or by[main.name].merged_into or by[leaf.name].status!='Merged' or not by[leaf.name].merged_into:
            frappe.throw('患者主索引已变化，请重新核对。')
        main=frappe.get_doc(IDENTITY,main.name,for_update=True);leaf=frappe.get_doc(IDENTITY,leaf.name,for_update=True)
    members=authorized_group(main.name,lock);by_parent={}
    for n,p in members:by_parent.setdefault(n.merged_into,[]).append(n.name)
    subtree=set();todo=[leaf.name]
    while todo:
        name=todo.pop()
        if name in subtree:frappe.throw('患者主索引关联存在循环。')
        subtree.add(name);todo.extend(by_parent.get(name,[]))
    left=[(n,p) for n,p in members if n.name in subtree];right=[(n,p) for n,p in members if n.name not in subtree]
    if not left or not right or main.name in subtree:frappe.throw('无法确定拆分范围，请联系管理员。')
    for _,p in members:preview_patient(p)
    return leaf,main,left,right


@business_whitelist(methods=['POST'])
def preview_split(patient):
    leaf,main,left,right=split_preview(patient)
    result=preview_public(leaf,main,left,right)
    result['notice']='拆分只解除所选主索引分支的身份映射；全部历史记录仍保留原患者和就诊编号。请逐项核对拆出范围。'
    return result


@business_whitelist(methods=['POST'])
@atomic
def request_split(patient,evidence,request_id,confirmed=False):
    if confirmed not in (1,'1',True):frappe.throw('请确认已实际核对拟拆分患者身份。')
    evidence=checked(text,evidence,'拆分申请依据',2000);key=request_key('patient-mpi-split',request_id);payload=digest([patient,evidence])
    old=frappe.db.get_value(REQUEST,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('同一请求编号不能用于不同患者。')
        return get_request(old.name)
    leaf,main,left,right=split_preview(patient,lock=True)
    sp=next(p for _,p in left if p.name==leaf.patient);tp=next(p for _,p in right if p.name==main.patient)
    doc=save(frappe.get_doc(dict(doctype=REQUEST,action_type='Split',original_parent=leaf.merged_into,source_identity=leaf.name,target_identity=main.name,
        source_patient=leaf.patient,target_patient=main.patient,source_version=str(leaf.modified),target_version=str(main.modified),
        source_patient_version=str(sp.modified),target_patient_version=str(tp.modified),source_group_digest=fingerprint(left),target_group_digest=fingerprint(right),
        status='Pending',evidence=evidence,requested_by=frappe.session.user,requested_at=now_datetime(),request_key=key,request_digest=payload)),'request')
    event(doc,'Split Requested',evidence)
    return get_request(doc.name)


@business_whitelist(methods=['POST'])
def get_history(patient):
    require_manager();person=pc.patient_doc(patient);leaf=identity_for(person.name);main=root(leaf)
    members=authorized_group(main.name);identities=[n.name for n,_ in members]
    names=frappe.get_all(REQUEST,or_filters={'source_identity':['in',identities],'target_identity':['in',identities]},pluck='name',order_by='requested_at desc,name desc',limit_page_length=MAX+1)
    if len(names)>MAX:frappe.throw('患者身份审核历史过多，请联系管理员。')
    rows=[]
    for name in names:
        old=list(getattr(frappe.local,'message_log',[]) or [])
        try:rows.append(get_request(name)['request'])
        except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError):pass
        finally:frappe.local.message_log=old
    return dict(rows=rows)


@business_whitelist(methods=['POST'])
def get_link_status(patient):
    pc.access();person=pc.patient_doc(patient);leaf=identity_for(person.name);main=root(leaf)
    if leaf.name==main.name:return dict(is_alias=False)
    primary=safely_readable(main.patient)
    if not primary:return dict(is_alias=False)
    return dict(is_alias=True,primary_patient=primary.name)
