"""Build a complete scoped discrete-time model from qualified local records."""
from rehab.function_access import business_functions
from collections import defaultdict
from datetime import datetime,timedelta
import json,math,time
import frappe
from frappe.utils import get_datetime,getdate,now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.planning_rules import normalize_members,member_at,merge_periods,subtract_periods,period_microseconds,grid_domains
from rehab.planning_calendar import EquipmentSnapshot,fetch
from rehab.optimization_rules import minute
from rehab.scheduling_api import _order


def risk_digest(order):
    value = {key:str(order.get(key) or '') for key in ('name','modified','patient','company','clinical_department','therapy_type','status','frequency','clinical_notes','start_date','end_date','sessions_planned','content_schema','order_digest','prescription_json')}
    from rehab.assignment_api import history, token
    rows = history(order)
    if rows: value['assignment_token'] = token(rows)
    from rehab.cross_order_policies import references
    limits=references(order.company,order.therapy_type)
    if limits:value['cross_order_limits']=limits
    return digest(value)


def listed(doctype,filters,fields,maximum=2000):
    result=frappe.get_list(doctype,filters=filters,fields=fields,limit_page_length=maximum+1,order_by='name')
    if len(result)>maximum:frappe.throw('本次机构、科室或日期范围过大，请缩小范围或明确候选资源。')
    return result


def in_clause(field,values):
    values=sorted(set(values))
    return (field+' in ('+','.join(['%s']*len(values))+')',values) if values else ('0=1',[])


def occupancy(patients,users,resources,start,end,exclude_appointment=None):
    """Global conflicts intentionally omit names, diagnoses and record text."""
    people={name:[] for name in patients};staff={name:[] for name in users};places={name:[] for name in resources}
    from rehab.patient_history_scope import cohorts
    identities=cohorts(patients)
    def add_patient(source,period):
        for requested,identity in identities.items():
            if source in identity['patients']:people[requested].append(period)
    clauses=[];params=[]
    for field,values in (('patient',patients),('assigned_to',users),('room',resources),('equipment',resources)):
        clause,part=in_clause(field,values);clauses.append(clause);params.extend(part)
    from rehab.execution_history import occupancy as actual_occupancy
    rows=actual_occupancy(patients,users,resources,start,end)
    if len(rows)>20000:frappe.throw('排程占用范围过大，请缩小日期或资源范围。')
    for row in rows:
        period=(get_datetime(row.starts_at),get_datetime(row.ends_at))
        add_patient(row.patient,period)
        if row.assigned_to in staff:staff[row.assigned_to].append(period)
        for key in (row.room,row.equipment):
            if key in places:places[key].append(period)
    from rehab.native_calendar import therapy_sessions
    rows=therapy_sessions(patients,users,start,end)
    if len(rows)>20000:frappe.throw('原生治疗记录占用范围过大，请缩小日期范围。')
    for row in rows:
        if not row.starts_at or not row.ends_at:continue
        period=(get_datetime(row.starts_at),get_datetime(row.ends_at))
        add_patient(row.patient,period)
        if row.user_id in staff:staff[row.user_id].append(period)
    from rehab.native_calendar import appointments
    rows=appointments(patients,users,start,end,exclude_appointment=exclude_appointment)
    if len(rows)>20000:frappe.throw('原生预约占用范围过大，请缩小日期范围。')
    for row in rows:
        left=get_datetime(row.starts_at);right=get_datetime(row.ends_at)
        period=(left,right)
        add_patient(row.patient,period)
        if row.user_id in staff:staff[row.user_id].append(period)
    return ({k:merge_periods(v) for k,v in people.items()},{k:merge_periods(v) for k,v in staff.items()},{k:merge_periods(v) for k,v in places.items()})


def merged_domains(values,grid):
    result=[]
    for low,high in sorted(values):
        if result and low<=result[-1][1]+grid:result[-1][1]=max(result[-1][1],high)
        else:result.append([low,high])
    return result


class InputBuilder:
    def __init__(self,requests,policy,configuration=None):
        self.requests=requests;self.policy=policy;self.anchor=get_datetime(policy['starts_on'])
        self.configuration=configuration or {}
        self.end=get_datetime(policy['ends_on'])+timedelta(days=1);self.now=now_datetime();self.clock=time.monotonic()
        self.orders={r['rehab_order']:_order(r['rehab_order'],planning=True) for r in requests}
        from rehab.team_dispatch import assert_no_pending
        for order in self.orders.values():assert_no_pending(order)
        from rehab.assignment_api import history
        self.assignments = {name: history(order) for name, order in self.orders.items()}
        from rehab.prescription_policy import Ledger
        self.prescriptions={name:Ledger(order) for name,order in self.orders.items()}
        companies={order.company for order in self.orders.values()}
        if len(companies)!=1:frappe.throw('同一批排程须属于同一机构。')
        self.company=next(iter(companies));departments={o.clinical_department for o in self.orders.values()}
        self.project_scopes={}
        self.mentoring={}
        self.versions=[]
        self.excess={}
        for row in requests:
            order=self.orders[row['rehab_order']]
            clinical=self.prescriptions[order.name].rules
            if clinical:
                if not clinical['duration_min']<=row['duration']<=clinical['duration_max']:frappe.throw('请求时长不符合医嘱签署范围。')
                if clinical['equipment']=='Required' and not row['need_equipment']:frappe.throw('此医嘱已签署必须使用设备，不能省略设备需求。')
            if risk_digest(order)!=row['risk_digest']:frappe.throw('医嘱内容或状态已变化，请重新读取并逐项核对注意事项。')
            count=frappe.db.count('Rehab Treatment Task',{'rehab_order':order.name,'status':['in',['Scheduled','Accepted','Completed']]})
            if count+row['count']>order.sessions_planned:self.excess[order.name]=max(0,order.sessions_planned-count)
            self.versions.append(dict(rehab_order=order.name,patient=order.patient,requested_count=row['count'],duration=row['duration'],
                order_modified=str(order.modified),order_digest=order.order_digest or '',risk_digest=row['risk_digest']))
        resource_filters={'company':self.company,'department':['in',list(departments)],'enabled':1}
        if self.configuration:
            kinds={'rooms':'Room'}
            if any(row['need_equipment'] for row in requests):kinds['equipment']='Equipment'
            visible=[]
            for key,kind in kinds.items():
                filters={**resource_filters,'resource_type':kind}
                if self.configuration[key]:filters['name']=['in',self.configuration[key]]
                visible.extend(listed('Rehab Resource',filters,['name']))
        else:
            visible=listed('Rehab Resource',resource_filters,['name'])
        self.resources={r.name:r for r in fetch('Rehab Resource','name,resource_name,resource_type,company,department,enabled,area,portable,asset,native_service_unit,equipment_category','name',[r.name for r in visible])}
        from rehab.project_equipment import allowed_categories, resource_categories
        self.project_device_types = {
            project: allowed_categories(project) for project in {order.therapy_type for order in self.orders.values()}
        }
        self.device_types = resource_categories(self.resources.values())
        self.areas={r.name:r for r in listed('Rehab Treatment Area',{'company':self.company,'department':['in',list(departments)]},['name','area_name','enabled','company','department'])}
        shift_filters={'company':self.company,'department':['in',list(departments)],'enabled':1,
                       'starts_at':['<',self.end],'ends_at':['>',self.anchor]}
        if self.configuration.get('staff'):shift_filters['therapist']=['in',self.configuration['staff']]
        self.shifts=listed('Rehab Staff Shift',shift_filters,['name','therapist','company','department','therapy_type','starts_at','ends_at','credential_reference','verified_by'],10000)
        from rehab.roster_absence import effective_shifts
        self.shifts=effective_shifts(self.shifts,self.anchor,self.end)
        users={r.therapist for r in self.shifts};self.users={r.name:r for r in fetch('User','name,enabled,user_type,full_name','name',users)}
        self.users={k:v for k,v in self.users.items() if v.enabled and v.user_type=='System User' and 'Rehab Therapist' in business_functions(k)}
        if len(self.users)>100:frappe.throw('每批最多使用 100 名候选治疗师，请明确治疗组或人员范围。')
        self.allowed={};patients={o.patient for o in self.orders.values()}
        patient_docs={name:frappe.get_doc('Patient',name) for name in patients}
        for user in self.users:
            if not _visible_link('Company',self.company,user):self.allowed[user]=set();continue
            try:self.allowed[user]={r.name for r in frappe.get_list('Patient',filters={'name':['in',list(patients)]},fields=['name'],user=user,limit_page_length=len(patients)) if frappe.has_permission('Patient','read',doc=patient_docs[r.name],user=user)}
            except frappe.PermissionError:self.allowed[user]=set()
        self.teams={};self.members={}
        for row in listed('Rehab Therapy Team',{'company':self.company,'department':['in',list(departments)],'enabled':1},['name']):
            team=frappe.get_doc('Rehab Therapy Team',row.name);self.teams[team.name]=team
            try:self.members[team.name]=normalize_members([r.as_dict() for r in team.members])
            except ValueError:frappe.throw('候选治疗组成员配置无效，请管理者核对。')
        self.people_busy,self.staff_busy,self.resource_busy=occupancy(patients,list(self.users),list(self.resources),self.anchor,self.end)
        self.equipment=EquipmentSnapshot(list(self.resources.values()));self.equipment_cache={};self.diagnostics=[]
        self.actor_alias={key:'t'+str(i) for i,key in enumerate(sorted(self.users))};self.room_alias={key:'r'+str(i) for i,key in enumerate(sorted(self.resources))}
        from rehab.patient_history_scope import cohorts
        identities=cohorts(patients);primary={k:v['primary_patient'] for k,v in identities.items()};aliases={k:'p'+str(i) for i,k in enumerate(sorted(set(primary.values())))}
        self.equipment_alias={key:'e'+str(i) for i,key in enumerate(sorted(self.resources))};self.patient_alias={k:aliases[v] for k,v in primary.items()}
        self.order_alias={key:'o'+str(i) for i,key in enumerate(sorted(self.orders))}
        self.unit_alias={key:'u'+str(i) for i,key in enumerate(sorted({r.native_service_unit for r in self.resources.values() if r.resource_type=='Room' and r.native_service_unit}))}
        self.native_appointments={};self.appointment_busy={}
        requested=[(row,self.orders[row['rehab_order']],name) for row in requests for name in row.get('native_appointments',[])]
        if requested:
            from rehab.appointment_link import can_choose,account,bound_task
            from rehab.appointment_link_rules import ACTIVE_APPOINTMENTS
            from rehab.native_calendar import appointment_period
            if not can_choose():frappe.throw('没有原生预约及执行人员信息的当前读取权限。',frappe.PermissionError)
            for row,order,name in requested:
                self.tick()
                if not _visible_link('Patient Appointment',name):frappe.throw('没有所选原生预约的读取权限。',frappe.PermissionError)
                doc=frappe.get_doc('Patient Appointment',name);doc.check_permission('read')
                if not doc.practitioner or not _visible_link('Healthcare Practitioner',doc.practitioner):frappe.throw('没有原生预约执行人员的读取权限。',frappe.PermissionError)
                period=appointment_period(doc);user=account(doc.practitioner)
                if (doc.status not in ACTIVE_APPOINTMENTS or doc.docstatus==2 or doc.appointment_based_on_check_in
                    or not period or doc.patient!=order.patient or doc.company!=order.company or not user or not doc.service_unit
                    or period[1]-period[0]!=timedelta(minutes=row['duration']) or bound_task(name)):
                    frappe.throw('所选预约须有效、未关联任务，并与医嘱患者、机构和申请时长一致。')
                self.native_appointments[name]=dict(name=name,order=order.name,patient=order.patient,therapist=user,
                    unit=doc.service_unit,start=period[0],end=period[1])
                if doc.service_unit in self.unit_alias:
                    from rehab.service_unit_capacity import assert_capacity
                    assert_capacity(doc.service_unit,order.company,[period],exclude_appointment=name)

    def tick(self):
        if time.monotonic()-self.clock>25:frappe.throw('计算候选范围过大，请缩小日期、人员或资源范围后重试。')

    def bands(self,shift,order=None):
        left=get_datetime(shift.starts_at);right=get_datetime(shift.ends_at);result=[]
        if not shift.credential_reference or not shift.verified_by:return result
        if order and (shift.department!=order.clinical_department or shift.therapy_type!=order.therapy_type):return result
        day=max(self.anchor.date(),left.date())
        while day<=min(self.end.date(),right.date()):
            clinical=self.prescriptions[order.name].rules if order else None
            if day.weekday() in self.policy['weekdays'] and (not clinical or day.weekday() in clinical['weekdays']) and (not order or (day>=getdate(order.start_date) and (not order.end_date or day<=getdate(order.end_date)))):
                a=max(left,datetime.combine(day,minute(self.policy['daily_start'])),self.anchor)
                if clinical:a=max(a,get_datetime(clinical['risk']['assessed_at']))
                b=min(right,datetime.combine(day,minute(self.policy['daily_end'])),self.end)
                if b>a:result.append((a,b))
            day+=timedelta(days=1)
        return result

    def resource_pool(self,row,order):
        rooms=[];equipment=[]
        allowed = self.project_device_types[order.therapy_type]
        room_scope=self.configuration.get('rooms')
        device_scope=self.configuration.get('equipment')
        for value in self.resources.values():
            if value.department!=order.clinical_department:continue
            if value.area and (value.area not in self.areas or not self.areas[value.area].enabled) and (value.resource_type=='Room' or not value.portable):continue
            if value.resource_type=='Room' and (not row['rooms'] or value.name in row['rooms']) and (not room_scope or value.name in room_scope):rooms.append(value)
            if (value.resource_type=='Equipment' and (not row['equipment'] or value.name in row['equipment'])
                    and (not device_scope or value.name in device_scope)
                    and (not allowed or self.device_types.get(value.name) in allowed)):
                equipment.append(value)
        for key,kind in (('rooms','Room'),('equipment','Equipment')):
            for name in row[key]:
                if name not in self.resources or self.resources[name].resource_type!=kind or self.resources[name].department!=order.clinical_department:
                    frappe.throw('所选场地或设备未启用、没有读取权限或不属于医嘱科室。',frappe.PermissionError)
        return rooms,equipment if row['need_equipment'] else [None]

    def alternatives(self,row,order):
        from rehab.optimization_conflicts import entry
        from rehab.staff_project_scope import allowed
        from rehab.team_mentoring import booking_mentor
        rooms,equipment=self.resource_pool(row,order);result=[];grid=self.policy['grid'];duration=row['duration']
        notes={}
        def issue(kind,name,reason):
            if len(notes)<80:
                notes[kind,name,reason]=entry(order.name,kind,name,reason)
        if not rooms:issue('Room',order.clinical_department,'该科室在候选范围内没有可用治疗场地。')
        if not equipment:issue('Equipment',order.therapy_type,'项目在候选范围内没有匹配的启用设备。')
        first=max(self.anchor.date(),getdate(order.start_date))
        last=min(self.end.date()-timedelta(days=1),getdate(order.end_date) if order.end_date else self.end.date())
        clinical=self.prescriptions[order.name].rules
        weekdays=set(self.policy['weekdays']) & (set(clinical['weekdays']) if clinical else set(range(7)))
        dates=(first+timedelta(days=index) for index in range(max(0,(last-first).days+1)))
        if not any(day.weekday() in weekdays for day in dates):
            issue('Frequency',order.name,'试算日期内没有医嘱有效期及治疗频次共同允许的日期。')
        eligible=False
        teams=[self.teams[row['team']]] if row['team'] and row['team'] in self.teams else list(self.teams.values())
        if row['team'] and row['team'] not in self.teams:frappe.throw('所选治疗组不可用或没有读取权限。',frappe.PermissionError)
        if row['assignment_mode']=='Individual':teams=[None]
        for shift in self.shifts:
            user=shift.therapist
            if user not in self.users or order.patient not in self.allowed[user] or (row['therapist'] and row['therapist']!=user):continue
            if shift.therapy_type!=order.therapy_type or shift.department!=order.clinical_department:continue
            key=(user,order.therapy_type)
            if key not in self.project_scopes:
                self.project_scopes[key]=allowed(user,order.company,order.therapy_type)
            if not self.project_scopes[key]:continue
            if not _visible_link('Medical Department',order.clinical_department,user):continue
            if not _visible_link('Therapy Type',order.therapy_type,user):continue
            for a,b in self.bands(shift,order):
                a=max(a,self.now.replace(second=0,microsecond=0));b=min(b,self.end)
                if b-a<timedelta(minutes=duration):continue
                for team in teams:
                    if team and (team.department!=order.clinical_department or not member_at(self.members[team.name],user,a.date())):continue
                    if team:
                        mentor_key=(team.name,user,order.therapy_type,a.date(),b.date())
                        if mentor_key not in self.mentoring:
                            _,error=booking_mentor(team,user,order.therapy_type,a,b)
                            self.mentoring[mentor_key]=not error
                        if not self.mentoring[mentor_key]:continue
                    eligible=True
                    for room in rooms:
                        for device in equipment:
                            self.tick()
                            if device and device.area and device.area!=room.area and not device.portable:
                                issue('Equipment',device.name,'固定设备与候选治疗场地不在同一治疗区。')
                                continue
                            blocked=[*self.people_busy[order.patient],*self.staff_busy[user],*self.resource_busy[room.name]]
                            if device:blocked.extend(self.resource_busy[device.name])
                            domains=[]
                            for left,right in subtract_periods([(a,b)],blocked):
                                if right-left<timedelta(minutes=duration):continue
                                key=(device.name if device else None,left,right,duration)
                                if key not in self.equipment_cache:
                                    self.equipment_cache[key]=grid_domains(self.anchor,left,right-timedelta(minutes=duration),duration,grid,
                                        self.equipment.boundaries(device.name) if device else [],
                                        (lambda x,y:self.equipment.available(device.name,x,y)) if device else (lambda x,y:True))
                                domains.extend(self.equipment_cache[key])
                            if domains:result.append({'therapist':user,'room':room.name,'equipment':device.name if device else None,
                                'therapy_team':team.name if team else None,'starts':merged_domains(domains,grid)})
                            else:
                                for kind,name,periods in (
                                    ('Staff',user,self.staff_busy[user]), ('Room',room.name,self.resource_busy[room.name]),
                                    ('Patient',order.patient,self.people_busy[order.patient]),
                                    ('Equipment',device.name,self.resource_busy[device.name]) if device else ('Equipment',None,()),
                                ):
                                    if any(x<b and y>a for x,y in periods):issue(kind,name,'候选区间内已有占用。')
                                if device and not blocked:
                                    issue('Equipment',device.name,'设备在候选区间未提供满足时长和排程步长的可用时段。')
                            for name in row.get('native_appointments',[]):
                                native=self.native_appointments[name];left,right=native['start'],native['end']
                                if native['therapist']!=user or native['unit']!=room.native_service_unit or left<a or right>b:continue
                                delta=(left-self.anchor).total_seconds()
                                if delta<0 or delta%60 or int(delta//60)%grid:continue
                                if name not in self.appointment_busy:
                                    self.appointment_busy[name]=occupancy([order.patient],[user],list(self.resources),left,right,exclude_appointment=name)
                                people,staff,places=self.appointment_busy[name]
                                busy=[*people[order.patient],*staff[user],*places[room.name],*(places[device.name] if device else [])]
                                if any(x<right and y>left for x,y in busy):continue
                                if device and not self.equipment.available(device.name,left,right):continue
                                from rehab.appointment_link import choose
                                choose(name,order,user,left,right,room,False)
                                offset=int(delta//60)
                                result.append({'therapist':user,'room':room.name,'equipment':device.name if device else None,
                                    'therapy_team':team.name if team else None,'native_appointment':name,'starts':[[offset,offset]]})
        # Duplicate qualifying shifts do not create duplicate alternatives.
        combined={}
        for value in result:
            key=tuple(value.get(k) for k in ('therapist','room','equipment','therapy_team','native_appointment'))
            if key not in combined:combined[key]=value
            else:combined[key]['starts']=merged_domains(combined[key]['starts']+value['starts'],grid)
        from rehab.assignment_rules import domains as assignment_domains
        result = []
        for value in combined.values():
            value['starts'] = assignment_domains(self.assignments[order.name], value['starts'], self.anchor,
                grid, value['therapist'], value['therapy_team'])
            if value['starts']: result.append(value)
        if not result:
            if not eligible and not any(item['kind']=='Frequency' for item in notes.values()):
                name=row['therapist'] if row['therapist'] in self.users else None
                issue('Staff',name,'未找到满足项目资质、人员权限、班次及团队条件的可排治疗师。')
            if not notes:issue('Combination',order.name,'无可用候选组合，请核对医嘱时长、分派限制或选定预约。')
            self.diagnostics.extend(notes.values())
        return result

    def build(self):
        staff={}
        for user in self.users:
            bands=[period for shift in self.shifts if shift.therapist==user and any(shift.therapy_type==o.therapy_type and shift.department==o.clinical_department for o in self.orders.values()) for period in self.bands(shift)]
            bands=merge_periods(bands);capacity=period_microseconds(bands)//1000000
            free=subtract_periods(bands,self.staff_busy[user]);busy=period_microseconds(bands)-period_microseconds(free)
            if capacity:staff[self.actor_alias[user]]={'capacity':capacity,'baseline':min(capacity,(busy+999999)//1000000)}
        payload={'schema':'rehab-solver-v1','horizon':int((self.end-self.anchor).total_seconds()/60),'grid':self.policy['grid'],
            'seconds':self.policy['seconds'],'time_weight':self.policy['time_weight'],'load_weight':self.policy['load_weight'],'staff':staff,'jobs':[]}
        if self.unit_alias:
            from rehab.service_unit_capacity import unit,periods
            from rehab.service_unit_rules import solver_busy
            payload['units']={};occupied=0
            for name,alias in self.unit_alias.items():
                _,limit=unit(name,self.company);existing=periods(name,self.anchor,self.end);occupied+=len(existing)
                if occupied>20000:frappe.throw('医疗服务单元占用范围过大，请缩小排程范围。')
                payload['units'][alias]={'capacity':limit,'busy':solver_busy(existing,self.anchor,payload['horizon'],limit)}
        appointment_alias={name:'a'+str(i) for i,name in enumerate(sorted(self.native_appointments))}
        if appointment_alias:
            payload['appointments']={}
            for name,alias in appointment_alias.items():
                item=self.native_appointments[name];user=item['therapist'];unit=item['unit']
                if user not in self.actor_alias or self.actor_alias[user] not in staff or unit not in self.unit_alias:
                    frappe.throw('所选预约缺少可用合格班次或关联的康复场地，请先核对。')
                seconds=(item['start']-self.anchor).total_seconds();duration=(item['end']-item['start']).total_seconds()
                if seconds<0 or seconds%60 or duration%60 or seconds+duration>payload['horizon']*60:
                    frappe.throw('所选预约须位于方案日期内且精确到分钟。')
                payload['appointments'][alias]=dict(patient=self.patient_alias[item['patient']],therapist=self.actor_alias[user],unit=self.unit_alias[unit],start=int(seconds//60),end=int((seconds+duration)//60),order=self.order_alias[item['order']])
        from rehab.prescription_policy import solver_constraints
        payload['prescriptions']={self.order_alias[name]:solver_constraints(self.orders[name],ledger,self.anchor,self.end) for name,ledger in self.prescriptions.items() if ledger.rules}
        mapping={};jobs={};variant_count=0
        for row in self.requests:
            order=self.orders[row['rehab_order']]
            if order.name in self.excess:
                from rehab.optimization_conflicts import entry
                options=[]
                self.diagnostics.append(entry(order.name,'Frequency',order.name,
                    f"该医嘱尚可安排 {self.excess[order.name]} 次，本批申请 {row['count']} 次。"))
            else:
                options=self.alternatives(row,order)
            for ordinal in range(1,row['count']+1):
                key='j'+str(len(payload['jobs']));variants=[]
                for value in options:
                    if self.actor_alias[value['therapist']] not in staff:continue
                    vid='v'+str(variant_count);variant_count+=1
                    if variant_count>10000:frappe.throw('本次完整资源组合超过 10000 项，请明确治疗组、人员或场地设备池。')
                    variant={'id':vid,'therapist':self.actor_alias[value['therapist']],'room':self.room_alias[value['room']],
                        'equipment':self.equipment_alias[value['equipment']] if value['equipment'] else None,
                        'unit':self.unit_alias.get(self.resources[value['room']].native_service_unit),'starts':value['starts']}
                    if value.get('native_appointment'):variant['appointment']=appointment_alias[value['native_appointment']]
                    variants.append(variant)
                    mapping[vid]={k:value[k] for k in ('therapist','room','equipment','therapy_team')}
                    if value.get('native_appointment'):mapping[vid]['native_appointment']=value['native_appointment']
                payload['jobs'].append(dict(id=key,patient=self.patient_alias[order.patient],order=self.order_alias[order.name],duration=row['duration'],earliest=0,
                    priority=row['priority'],ordinal=ordinal,daily_limit=row['daily_limit'],gap_days=row['gap_days'],gap_minutes=row['gap_minutes'],variants=variants))
                jobs[key]={'rehab_order':order.name,'patient':order.patient,'ordinal':ordinal,'duration':row['duration']}
        used={v['therapist'] for j in payload['jobs'] for v in j['variants']}|{v['therapist'] for v in payload.get('appointments',{}).values()};payload['staff']={k:v for k,v in staff.items() if k in used} or {'t0':{'capacity':1,'baseline':0}}
        from rehab.cross_order_runtime import compile_limits
        shared=compile_limits(self.orders,self.order_alias,self.anchor,self.end)
        if shared:payload['group_limits']=shared
        self.tick()
        return payload,{'variants':mapping,'jobs':jobs,'anchor':str(self.anchor),'diagnostics':self.diagnostics}
