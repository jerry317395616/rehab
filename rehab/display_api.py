"""Regional operations aggregates. Never return patients, beds or clinical text."""
from rehab.function_access import business_whitelist, business_functions
from collections import defaultdict,Counter
from datetime import timedelta
import hashlib
import frappe
from frappe.utils import get_datetime,getdate,now_datetime
from rehab.permissions import ROLES,is_manager
from rehab.assessment_api import _visible_link,_query_for
from rehab.display_scope import display_only,read_scope,DISPLAY_ROLE
from rehab.planning_rules import merge_periods,period_minutes,workload,normalize_members,member_at
from rehab.planning_calendar import EquipmentSnapshot,fetch
from rehab.equipment_availability import availability


def access():
    user=frappe.session.user
    if user=='Guest' or not (is_manager() or ROLES.intersection(business_functions()) or display_only()):
        frappe.throw('当前账号没有运营大屏访问权限。',frappe.PermissionError)


@business_whitelist()
def get_options():
    access()
    if display_only():
        scopes=[]
        for row in frappe.db.sql('select name,scope_title from `tabRehab Display Scope` where enabled=1 and display_user=%s order by scope_title limit 101',
                (frappe.session.user,),as_dict=True):
            try:
                doc,issuer,areas=read_scope(row.name)
                scopes.append({'name':doc.name,'label':doc.scope_title,'areas':[{'name':a.name,'label':a.display_label} for a in areas]})
            except frappe.PermissionError:continue
        return {'display_only':True,'scopes':scopes,'today':str(getdate(now_datetime())),'timezone':frappe.utils.get_system_timezone(),'refresh_seconds':5}
    companies=frappe.get_list('Company',fields=['name'],order_by='name',limit_page_length=101)
    areas=frappe.get_list('Rehab Treatment Area',filters={'enabled':1},fields=['name','company','department','display_label'],order_by='company,display_label',limit_page_length=2001)
    if len(areas)>2000 or len(companies)>100:frappe.throw('可见机构或区域过多，请先限定账号的机构权限。')
    default=frappe.defaults.get_user_default('Company')
    return {'display_only':False,'companies':companies,'areas':areas,'default_company':default if any(r.name==default for r in companies) else None,
        'today':str(getdate(now_datetime())),'timezone':frappe.utils.get_system_timezone(),'refresh_seconds':5,'can_configure':is_manager()}


@business_whitelist()
def home_route():
    access()
    return 'rehab-resource-board' if display_only() else 'rehab-workbench'


def context(company,area,scope,date):
    access();today=getdate(now_datetime());day=getdate(date) if date else today
    if display_only():
        if day!=today:frappe.throw('专用大屏账号仅展示当前日期。',frappe.PermissionError)
        doc,basis,areas=read_scope(scope)
        if company and company!=doc.company:frappe.throw('展示机构不在授权范围内。',frappe.PermissionError)
        if area and area not in {r.name for r in areas}:frappe.throw('展示区域不在授权范围内。',frappe.PermissionError)
        return doc.company,basis,[r for r in areas if not area or r.name==area],False,day
    if not company or not _visible_link('Company',company):frappe.throw('请选择有读取权限的机构。',frappe.PermissionError)
    if abs((day-today).days)>31:frappe.throw('运营查询日期须在今天前后 31 天内。')
    filters={'company':company,'enabled':1}
    if area:filters['name']=area
    areas=frappe.get_list('Rehab Treatment Area',filters=filters,fields=['name','company','department','display_label'],order_by='display_label',limit_page_length=2001)
    if len(areas)>2000:frappe.throw('请限定展示区域。')
    if area and not areas:frappe.throw('所选区域不存在或没有读取权限。',frappe.PermissionError)
    return company,frappe.session.user,areas,not bool(area),day


def token(kind,value,company,day):return hashlib.sha256((kind+'|'+value+'|'+company+'|'+str(day)).encode()).hexdigest()[:14]


@business_whitelist()
def get_board(company=None,area=None,scope=None,date=None):
    company,basis,areas,include_unmapped,day=context(company,area,scope,date)
    start=get_datetime(day);end=start+timedelta(days=1);names=[row.name for row in areas]
    task_query=_query_for('Rehab Treatment Task',basis)
    where=[];params=[company,start,end]
    if names:where.append('area in ('+','.join(['%s']*len(names))+')');params.extend(names)
    if include_unmapped:where.append("(area is null or area='')")
    if not where:where=['0=1']
    tasks=frappe.db.sql("select area,therapy_team,assigned_to,room,equipment,starts_at,ends_at,status from `tabRehab Treatment Task` where company=%s and starts_at>=%s and starts_at<%s and name in ("+task_query+') and ('+' or '.join(where)+') limit 20001',params,as_dict=True)
    if len(tasks)>20000:frappe.throw('所选区域任务过多，请按区域分别展示。')
    resource_query=_query_for('Rehab Resource',basis)
    where_resources=[];rparams=[company]
    if names:where_resources.append('area in ('+','.join(['%s']*len(names))+')');rparams.extend(names)
    if include_unmapped:where_resources.append("(area is null or area='')")
    resources=frappe.db.sql("select name,resource_type,display_label,company,department,area,enabled,asset from `tabRehab Resource` where company=%s and name in ("+resource_query+') and ('+' or '.join(where_resources or ['0=1'])+') order by name limit 2001',rparams,as_dict=True)
    if len(resources)>2000:frappe.throw('所选区域资源过多，请分区展示。')
    states=EquipmentSnapshot(resources);clock=now_datetime()
    shift_query=_query_for('Rehab Staff Shift',basis)
    departments={row.department for row in areas}|{row.department for row in resources}
    shifts=[]
    if departments:
        shifts=frappe.db.sql("select therapist,company,department,starts_at,ends_at from `tabRehab Staff Shift` where company=%s and enabled=1 and coalesce(credential_reference,'')!='' and coalesce(verified_by,'')!='' and starts_at<%s and ends_at>%s and department in ("+','.join(['%s']*len(departments))+') and name in ('+shift_query+') order by starts_at,name limit 10001',[company,end,start,*sorted(departments)],as_dict=True)
    if len(shifts)>10000:frappe.throw('班次范围过大，请按区域分别展示。')
    from rehab.roster_absence import effective_shifts
    shifts=effective_shifts(shifts,start,end)
    teams=frappe.get_list('Rehab Therapy Team',filters={'company':company},fields=['name','display_label'],user=basis,order_by='name',limit_page_length=2001)
    if len(teams)>2000:frappe.throw('治疗组范围过大，请限定区域。')
    team_labels={row.name:row.display_label or '治疗组'+str(index+1).zfill(2) for index,row in enumerate(teams)}
    aliases={}
    for team in teams:
        doc=frappe.get_doc('Rehab Therapy Team',team.name)
        try:members=normalize_members([row.as_dict() for row in doc.members])
        except ValueError:continue
        for member in members:
            if member_at(members,member['therapist'],day):aliases.setdefault(member['therapist'],member['public_alias'])
    roster=defaultdict(list);person_tasks=defaultdict(list);resource_tasks=defaultdict(list)
    for row in shifts:roster[row.therapist].append((max(start,get_datetime(row.starts_at)),min(end,get_datetime(row.ends_at))))
    for row in tasks:
        person_tasks[row.assigned_to].append(row)
        for name in (row.room,row.equipment):
            if name:resource_tasks[name].append(row)
    personnel=[]
    users=sorted(set(roster)|set(person_tasks));counts=Counter(aliases.get(user) for user in users if aliases.get(user))
    for index,user in enumerate(users):
        values=person_tasks[user];periods=[(get_datetime(r.starts_at),get_datetime(r.ends_at)) for r in values if r.status in ('Scheduled','Accepted','Completed')]
        capacity=period_minutes(roster[user],start,end);booked=period_minutes(periods,start,end)
        label=aliases.get(user) or '治疗师'+str(index+1).zfill(2)
        if counts.get(label,0)>1:label+=' · '+str(index+1).zfill(2)
        personnel.append({'key':token('staff',user,company,day),'label':label,'capacity_minutes':round(capacity,1),'booked_minutes':round(booked,1),
            'load_percent':round(booked/capacity*100,1) if capacity else None,**workload(Counter(r.status for r in values)),
            'shifts':[{'start':str(a),'end':str(b)} for a,b in sorted(set(roster[user]))]})
    equipment=[];rooms=[]
    for index,resource in enumerate(resources):
        values=resource_tasks[resource.name];periods=[(get_datetime(r.starts_at),get_datetime(r.ends_at)) for r in values if r.status in ('Scheduled','Accepted','Completed')]
        row={'key':token('resource',resource.name,company,day),'label':resource.display_label or ('设备' if resource.resource_type=='Equipment' else '场地')+str(index+1).zfill(2),
            'area':token('area',resource.area or 'unmapped',company,day),'booked_minutes':round(period_minutes(periods,start,end),1),**workload(Counter(r.status for r in values))}
        if resource.resource_type=='Equipment':
            messages=list(frappe.local.message_log or [])
            try:
                state=availability(resource,clock,clock+timedelta(minutes=30),False,states)
                row.update(available=state['available'],reasons=state['reasons'])
            except frappe.ValidationError:
                row.update(available=False,reasons=['设备校验资料需核对'])
                frappe.local.message_log=messages
            equipment.append(row)
        else:row['available']=bool(resource.enabled);rooms.append(row)
    area_rows=[]
    for row in areas:
        values=[t for t in tasks if t.area==row.name]
        area_rows.append({'key':token('area',row.name,company,day),'label':row.display_label,**workload(Counter(r.status for r in values))})
    if include_unmapped:
        values=[r for r in tasks if not r.area]
        area_rows.append({'key':token('area','unmapped',company,day),'label':'未记录区域',**workload(Counter(r.status for r in values))})
    groups=[]
    for name in sorted({r.therapy_team or '' for r in tasks}):
        values=[r for r in tasks if (r.therapy_team or '')==name]
        groups.append({'key':token('team',name or 'unmapped',company,day),'label':team_labels.get(name,'治疗组代号未配置' if name else '未记录治疗组'),**workload(Counter(r.status for r in values))})
    return {'schema':'rehab-display-v1','date':str(day),'generated_at':str(clock),'timezone':frappe.utils.get_system_timezone(),
        'refresh_seconds':5,'summary':workload(Counter(r.status for r in tasks)), 'areas':area_rows,'teams':groups,'personnel':personnel,'equipment':equipment,'rooms':rooms,
        'basis':'运营大屏只提供授权范围内的汇总与资源代号。人员负荷按所选区域任务和可见科室班次计算；资源调配以排程实时校验为准。设备状态为当前登记状态。'}
