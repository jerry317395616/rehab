"""Team/area edits preserve the company and existing active assignments."""
from rehab.function_access import requires_supervision, business_functions
import frappe
from frappe.model.document import Document
from frappe.utils import getdate,get_datetime
from rehab.assessment_api import _visible_link,_query_for
from rehab.permissions import ROLES,is_manager
from rehab.planning_rules import normalize_members,member_at

TEAM_MEMBER_ROLES = ('Member', 'Coordinator', 'Mentor')


def deny(message):frappe.throw(message,frappe.PermissionError)


def query(user=None):
    user=user or frappe.session.user
    if user=='Guest' or not (is_manager(user) or ROLES.intersection(business_functions(user))):return '1=0'
    try:return 'company in ('+_query_for('Company',user)+') and department in ('+_query_for('Medical Department',user)+')'
    except frappe.PermissionError:return '1=0'


def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user;action=ptype or permission_type or 'read'
    if user=='Guest' or action not in ('read','select','write','create'):return False
    if action in ('write','create') and not is_manager(user):return False
    return bool((is_manager(user) or ROLES.intersection(business_functions(user))) and _visible_link('Company',doc.company,user) and _visible_link('Medical Department',doc.department,user))


def current(doctype,name,lock=False):
    if not isinstance(name,str) or not name or len(name)>140:frappe.throw('治疗组或区域编号无效。')
    if lock:
        names=frappe.db.sql(f'select name from `tab{doctype}` where name=%s for update nowait',(name,))
        if not names:frappe.throw('治疗组或区域不存在。')
    doc=frappe.get_doc(doctype,name,for_update=lock);doc.check_permission('read')
    if doctype == 'Rehab Treatment Area':
        from rehab.equipment_console import area_permission
        if not area_permission(doc, 'read'):deny('无权读取所选治疗区域。')
    elif doctype != 'Rehab Therapy Team' and not permission(doc,'read'):
        deny('无权读取所选治疗组或区域。')
    return doc


def check_team(name,therapist,order,start,end,lock=False,validate_mentor=False):
    if not name:return None
    doc=current('Rehab Therapy Team',name,lock)
    if not doc.enabled or doc.company!=order.company or doc.department!=order.clinical_department:
        frappe.throw('治疗组须启用，且属于医嘱对应的机构和科室。')
    try:members=normalize_members([row.as_dict() for row in doc.members])
    except ValueError as error:frappe.throw(str(error))
    value=member_at(members,therapist,getdate(start))
    if not value or not member_at(members,therapist,getdate(end)):
        frappe.throw('指定治疗师在此治疗日期不属于所选治疗组。')
    if validate_mentor:
        from rehab.team_mentoring import for_booking
        for_booking(doc,therapist,order.therapy_type,start,end,lock)
    return {'name':doc.name,'label':doc.team_name,'public_alias':value['public_alias']}


def check_area(resource,order,lock=False):
    if not resource.get('area'):return None
    doc=current('Rehab Treatment Area',resource.area,lock)
    if not doc.enabled or doc.company!=order.company or doc.department!=order.clinical_department:
        frappe.throw('治疗区域须启用，且属于医嘱对应的机构和科室。')
    return doc


def booking_labels(order,therapist,room,team,start,end,lock=True):
    place=frappe.get_doc('Rehab Resource',room)
    area=check_area(place,order,lock)
    group=check_team(team,therapist,order,start,end,lock,validate_mentor=True)
    return {'area':area.name if area else None,'area_label':area.area_name if area else None,
        'therapy_team':group['name'] if group else None,'team_label':group['label'] if group else None,
        'team_member_alias':group['public_alias'] if group else None}


def assert_task_planning(task,start=None,end=None,lock=True):
    from rehab.prescription_policy import assert_task
    assert_task(task,start,end,lock)
    from rehab.native_calendar import assert_no_appointments
    from rehab.appointment_link import validate_task
    appointment=validate_task(task,lock)
    from rehab.therapy_resources import frozen
    assert_no_appointments(task.patient,task.assigned_to if frozen(task)["requires_therapist"] else None,get_datetime(start or task.starts_at),get_datetime(end or task.ends_at),lock,exclude_appointment=appointment)
    order=frappe._dict(company=task.company,clinical_department=task.department)
    if task.get('therapy_team'):
        check_team(task.therapy_team,task.assigned_to,order,start or task.starts_at,end or task.ends_at,lock)
    if task.get('area'):
        place=frappe.get_doc('Rehab Resource',task.room,for_update=lock)
        if place.get('area')!=task.area:frappe.throw('场地归属区域与排程快照不一致，请核对。')
        check_area(place,order,lock)


class PlanningMaster(Document):
    def validate(self):
        if self.doctype == 'Rehab Therapy Team':
            from rehab.team_catalog import validate_master
            return validate_master(self)
        from rehab.resource_workspace import editing_area
        if not is_manager() and not editing_area(self):deny('仅康复管理者可维护治疗组和区域。')
        if self.doctype=='Rehab Treatment Area' and self.get_doc_before_save() and self.get_doc_before_save().enabled and not self.enabled:
            if frappe.db.get_value('Rehab Resource',{'area':self.name,'enabled':1},'name',for_update=True):
                frappe.throw('请先处理区域内启用的场地和设备，再停用治疗区域。')
        for dt,key in (('Company','company'),('Medical Department','department')):
            if not _visible_link(dt,self.get(key)):deny('没有所选机构或科室的读取权限。')
        if self.docstatus:deny('治疗组和区域通过启用状态管理，不能直接作废。')
        old=self.get_doc_before_save()
        if old and (old.company!=self.company or old.department!=self.department):
            frappe.throw('已有治疗组和区域的机构、科室不能改写，请新建配置保留历史。')
        members=[]
        if self.doctype=='Rehab Therapy Team':
            try:members=normalize_members([row.as_dict() for row in self.members])
            except ValueError as error:frappe.throw(str(error))
            day=getdate()
            for child in self.members:
                if child.get('member_role') and child.member_role not in TEAM_MEMBER_ROLES:
                    frappe.throw('治疗组成员角色无效。')
            for row in members:
                if row['end']<day:
                    continue
                staff=frappe.db.get_value('User',row['therapist'],['enabled','user_type'],as_dict=True)
                if not staff or not staff.enabled or staff.user_type!='System User' or 'Rehab Therapist' not in business_functions(row['therapist']):
                    frappe.throw('组内成员须为已启用、具有康复治疗师角色的系统账号。')
                if not _visible_link('Company',self.company,row['therapist']):deny('组内成员没有所选机构权限。')
            from rehab.team_mentoring import validate_relationships
            validate_relationships(self,day)
            lead=self.get('team_lead')
            if lead:
                from rehab.staff_project_scope import profile
                lead_scope=profile(self.company,lead)
                if (not member_at(members,lead,day) or not _visible_link('Medical Department',self.department,lead)
                        or requires_supervision(lead) or lead_scope and lead_scope.mentor):
                    frappe.throw('组长须为当前在组且有本组科室权限的正式治疗师。')
        if old:
            if self.doctype=='Rehab Therapy Team' and old.enabled and not self.enabled:
                from rehab.team_dispatch import retirement_pending
                frappe.db.sql("select name from `tabRehab Therapy Team` where name=%s for update nowait",(self.name,))
                retirement_pending(self,lock=True)
            field='therapy_team' if self.doctype=='Rehab Therapy Team' else 'area'
            tasks=frappe.db.sql(f"select assigned_to,starts_at,ends_at from `tabRehab Treatment Task` where {field}=%s and status in ('Scheduled','Accepted') order by name for update nowait",(self.name,),as_dict=True)
            if tasks and not self.enabled:frappe.throw('仍有未关闭治疗任务使用此配置，请先调整任务再停用。')
            for task in tasks:
                if self.doctype != 'Rehab Therapy Team':
                    continue
                first,last=getdate(task.starts_at),getdate(task.ends_at)
                if not all(member_at(members,task.assigned_to,at) for at in (first,last)):
                    frappe.throw('成员调整会使已有未关闭任务脱离治疗组，请先转派或处理对应任务。')
                from rehab.team_mentoring import assigned_teacher
                if assigned_teacher(old,task.assigned_to,first,last) and not assigned_teacher(self,task.assigned_to,first,last):
                    frappe.throw('成员调整会使已有未关闭任务失去组内带教，请先更换老师或处理对应任务。')

    def on_update(self):
        old=self.get_doc_before_save()
        if self.doctype=='Rehab Therapy Team' and old and old.enabled and not self.enabled:
            from rehab.team_dispatch import return_pending
            self.flags.dispatch_returned=return_pending(self)

    def on_trash(self,*args,**kwargs):deny('治疗组和区域须保留追溯，请停用，不能删除或重命名。')
    before_rename=on_trash
    before_discard=on_trash
