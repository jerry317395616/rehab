"""Native-template visibility and controlled publication of the app-owned scoring field."""
import json
import frappe
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import base_snapshot,build_snapshot,digest
from rehab.assessment_profile_rules import PROFILE,EVENT,NATIVE_FIELD,profile,exported
from rehab.knowledge_permissions import staff
from rehab.protocol_permissions import fields_allowed
from rehab.insurance_sources import own_fields
from rehab.screening_rules import operation
from rehab.system_admin_bootstrap import ROLE as SYSTEM_ADMIN_ROLE

TEMPLATE='Patient Assessment Template'
TEMPLATE_FIELDS={'scale_min','scale_max','assessment_description','parameters',NATIVE_FIELD}
FIELDS={'name','template','title','version','status','created_by','reviewer','reviewed_by','reviewed_at','review_note','content_json','content_digest','active_key','modified'}
EVENT_FIELDS={'profile','actor','event_time','action','reason','content_digest'}


def deny(message='没有量表评分规则及其原生来源的当前权限。'):frappe.throw(message,frappe.PermissionError)


def scale_admin(user=None):
    user = user or frappe.session.user
    if user in ("Administrator", "Guest") or SYSTEM_ADMIN_ROLE not in frappe.get_roles(user):
        return False
    account = frappe.db.get_value("User", user, ("enabled", "user_type"), as_dict=True)
    return bool(account and account.enabled and account.user_type == "System User"
                and not frappe.db.get_value("Role", SYSTEM_ADMIN_ROLE, "disabled"))


def library_staff(user=None):
    return scale_admin(user) or staff(user)


def admin_fields_allowed(user):
    if not frappe.has_permission(TEMPLATE, "read", user=user):
        return False
    # The application owns these private projections. Their field scope follows
    # the native scale catalogue for this role, without granting generic access.
    levels = set(frappe.get_meta(TEMPLATE).get_permlevel_access(permission_type="read", user=user))
    for doctype, fields in ((PROFILE, FIELDS), (EVENT, EVENT_FIELDS)):
        meta = frappe.get_meta(doctype)
        for key in fields - {"name", "modified"}:
            field = meta.get_field(key)
            if not field or field.permlevel not in levels:
                return False
    return True


def template_allowed(user=None):
    user=user or frappe.session.user
    if not fields_allowed(TEMPLATE,TEMPLATE_FIELDS,user):return False
    if user=='Administrator':return True
    meta=frappe.get_meta(TEMPLATE);child=frappe.get_meta(meta.get_field('parameters').options)
    return child.get_field('assessment_parameter').permlevel in set(meta.get_permlevel_access(permission_type='read',user=user))


def source(name,user=None,lock=False):
    user=user or frappe.session.user
    if not template_allowed(user) or not _visible_link(TEMPLATE,name,user):deny()
    if lock:
        frappe.db.sql('select name from `tabPatient Assessment Template` where name=%s for update nowait',(name,))
        child=frappe.get_meta(TEMPLATE).get_field('parameters').options
        frappe.db.sql(f"select name from `tab{child}` where parent=%s and parenttype=%s and parentfield='parameters' for update nowait",(name,TEMPLATE))
    from rehab.insurance_current import current_sources,read_doc,source_visible
    with current_sources():
        if not source_visible(TEMPLATE,name,user):deny()
        return read_doc(TEMPLATE,name)


def own_access(user=None):
    user = user or frappe.session.user
    if not template_allowed(user):
        deny()
    if scale_admin(user):
        if not admin_fields_allowed(user):
            deny()
    elif not staff(user) or not own_fields(PROFILE,FIELDS,user) or not own_fields(EVENT,EVENT_FIELDS,user):
        deny()


def pointer(value):
    full=profile(value)
    return dict(schema='rehab-assessment-profile-pointer-v1',definition=full['definition'],version=full['version'],content_digest=full['content_digest'])


def resolved_snapshot(doc,user=None):
    """The native field is a pointer; never expose library content via generic native APIs."""
    data=doc.as_dict();raw=data.get(NATIVE_FIELD)
    if not raw:return build_snapshot(data)
    try:
        value=json.loads(raw)
        if value.get('schema')=='rehab-assessment-profile-disabled-v1':return build_snapshot(data)
        if not own_fields(PROFILE,FIELDS,user):deny('当前账号缺少评分来源字段权限。')
        if set(value)!={'schema','definition','version','content_digest'} or value['schema']!='rehab-assessment-profile-pointer-v1':frappe.throw('量表评分版本指向无效。')
        from rehab.insurance_current import current_sources,read_doc
        with current_sources():definition=read_doc(PROFILE,value['definition'])
        full=exported(definition.content_json,definition.name,definition.version)
        if definition.status!='Published' or definition.template!=doc.name or pointer(full)!=value:frappe.throw('量表当前评分版本已失效或不一致，请重新核定。')
        data[NATIVE_FIELD]=full
        return build_snapshot(data)
    except ValueError as error:frappe.throw(str(error))


def native_guard(doc,method=None):
    old=doc.get_doc_before_save();before=old.get(NATIVE_FIELD) if old else None;after=doc.get(NATIVE_FIELD)
    if operation() != "assessment-profile" and scale_admin():
        deny("请通过量表题库管理新增或修订量表，由指定审核人发布。")
    if before and operation()!='assessment-profile':
        def structure(value):
            return (value.scale_min, value.scale_max, value.assessment_description,
                    tuple(row.assessment_parameter for row in value.parameters))
        if structure(old)!=structure(doc):
            deny('已有评分版本的量表须通过量表题库管理修订题目及说明。')
    if str(before or '')!=str(after or ''):
        if operation()!='assessment-profile':deny('已审核逐项评分只能通过量表规则的独立审核或停用流程更新。')
        if before and not after:deny('不能清空已审核评分并自动回退原生分值，请审核明确的新评分版本。')
        if after:
            raw=json.loads(after)
            if isinstance(raw,dict) and raw.get('schema')=='rehab-assessment-profile-disabled-v1':
                definition=frappe.get_doc(PROFILE,raw.get('definition'))
                if set(raw)!={'schema','definition','version'} or definition.template!=doc.name or definition.status!='Withdrawn' or raw['version']!=definition.version:deny('评分停用标记与实际版本不一致。')
                return
            definition=frappe.get_doc(PROFILE,raw.get('definition'));value=exported(definition.content_json,definition.name,definition.version)
            if definition.status!='Published' or definition.template!=doc.name or raw!=pointer(value):deny('评分来源不是同一量表的当前审核版本。')
            from rehab.assessment_profile_rules import apply_profile
            apply_profile(base_snapshot(doc.as_dict()),value)


def set_native(doc,value):
    stored=pointer(value) if value and value.get('schema')!='rehab-assessment-profile-disabled-v1' else value
    doc.set(NATIVE_FIELD,json.dumps(stored,ensure_ascii=False,sort_keys=True,separators=(',',':')) if stored else None)
    doc.save(ignore_permissions=True)


def prevent_template_rename(doc,method=None,old=None,new=None,merge=False,**kwargs):
    if frappe.db.table_exists(PROFILE) and frappe.db.exists(PROFILE,{'template':old or doc.name}):deny('该量表已有受控评分版本，请保留原始编号，修订应建立新版本或新量表。')


def require_published(task, scoring, lock=False):
    info = frappe.db.get_value(
        PROFILE,
        scoring["definition"],
        ["template", "status", "version", "content_digest"],
        as_dict=True,
        for_update=lock,
    )
    raw = frappe.db.get_value(
        TEMPLATE, task.assessment_template, NATIVE_FIELD, for_update=lock
    )
    if (
        not info
        or info.status != "Published"
        or info.template != task.assessment_template
        or info.content_digest != scoring["content_digest"]
        or info.version != scoring["version"]
        or not raw
        or json.loads(raw) != pointer(scoring)
    ):
        frappe.throw("量表版本已更新或停用，请联系医护人员。")
