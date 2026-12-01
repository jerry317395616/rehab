"""Explicit delegation of non-identifying operational aggregates only.

Display accounts get no patient, treatment, native company or asset permission.
Each grant is constrained by its issuer's current task/shift/area permissions.
"""
from rehab.function_access import business_functions, dedicated_identity
import frappe
from frappe.model.document import Document
from rehab.assessment_api import _visible_link,_query_for
from rehab.permissions import ROLES,is_manager
from rehab.planning_masters import current

DISPLAY_ROLE='Rehab Operations Display'


def display_only(user=None):
    user=user or frappe.session.user
    roles=set(business_functions(user))
    return (DISPLAY_ROLE in roles or dedicated_identity(user, DISPLAY_ROLE)) and roles <= {DISPLAY_ROLE,'All','Desk User','Guest'}


def native_query(user=None):
    # Upstream "All" may have select-only master access even without read.
    # Restrict only dedicated screens; never change native permission tables.
    return '1=0' if display_only(user) else ''


def native_permission(doc,ptype=None,user=None,**kwargs):
    # Frappe controller hooks can deny existing rights, never grant new ones.
    return not display_only(user)


def query(user=None):
    user=user or frappe.session.user
    if user=='Guest':return '1=0'
    if display_only(user):return '1=0'
    if not (is_manager(user) or 'Rehab Auditor' in business_functions(user)):return '1=0'
    try:return 'company in ('+_query_for('Company',user)+')'
    except frappe.PermissionError:return '1=0'


def permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user;action=ptype or permission_type or 'read'
    if user=='Guest' or action not in ('read','select','create','write'):return False
    if display_only(user):return False
    if action in ('create','write') and not is_manager(user):return False
    return bool((is_manager(user) or 'Rehab Auditor' in business_functions(user)) and _visible_link('Company',doc.company,user))


def read_scope(name):
    if not isinstance(name,str) or not name or len(name)>140:frappe.throw('展示授权编号无效。')
    screen=display_only()
    # Raw grant documents include owner/modified_by metadata as well as private
    # issuer fields. Screens have no grant-document permission: this narrow
    # ownership predicate authorizes only the separate aggregate projection.
    visible=(frappe.db.sql('select name from `tabRehab Display Scope` where name=%s and display_user=%s and enabled=1 limit 1',
        (name,frappe.session.user)) if screen else frappe.get_list('Rehab Display Scope',filters={'name':name},fields=['name'],limit_page_length=1))
    if not visible:frappe.throw('没有此区域的展示授权。',frappe.PermissionError)
    doc=frappe.get_doc('Rehab Display Scope',name)
    if not screen:doc.check_permission('read')
    issuer=doc.granted_by
    if not doc.enabled or not issuer or not is_manager(issuer) or not frappe.db.get_value('User',issuer,'enabled'):
        frappe.throw('展示授权已失效，请由康复管理者重新核验。',frappe.PermissionError)
    if not _visible_link('Company',doc.company,issuer):frappe.throw('展示授权依据账号的机构权限已变化。',frappe.PermissionError)
    areas=[]
    for row in doc.areas:
        if _visible_link('Rehab Treatment Area',row.area,issuer):
            area=frappe.get_doc('Rehab Treatment Area',row.area)
            if area.enabled and area.company==doc.company:areas.append(area)
    if not areas:frappe.throw('展示授权当前没有可用区域。',frappe.PermissionError)
    return doc,issuer,areas


class DisplayScopeDocument(Document):
    def validate(self):
        if not is_manager():frappe.throw('仅康复管理者可配置专用大屏授权。',frappe.PermissionError)
        if not _visible_link('Company',self.company):frappe.throw('没有所选机构权限。',frappe.PermissionError)
        if self.docstatus:frappe.throw('展示授权通过启用状态管理。',frappe.PermissionError)
        staff=frappe.db.get_value('User',self.display_user,['enabled','user_type'],as_dict=True)
        if not staff or not staff.enabled or staff.user_type!='System User' or not display_only(self.display_user):
            frappe.throw('请选择仅具有专用大屏角色的已启用系统账号；不能用临床账号作为专用大屏账号。')
        if not self.areas or len(self.areas)>30 or len({r.area for r in self.areas})!=len(self.areas):
            frappe.throw('请配置 1 至 30 个不重复的展示区域。')
        for row in self.areas:
            area=current('Rehab Treatment Area',row.area)
            if not area.enabled or area.company!=self.company:frappe.throw('展示区域须启用并属于同一机构。')
        self.granted_by=frappe.session.user

    def on_trash(self,*args,**kwargs):frappe.throw('展示授权须保留追溯，请停用，不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_discard=on_trash
