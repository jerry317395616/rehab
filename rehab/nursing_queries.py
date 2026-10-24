"""Permission-filtered nursing tasks and medical orders, with current-bed search."""
from datetime import timedelta
import frappe
from frappe.utils import getdate, now_datetime
from rehab.assessment_api import _check_links, _visible_link
from rehab.assessment_rules import integer, validate_note
from rehab.care_catalog import require_access, rule
from rehab.inpatient_context import ACTIVE_ADMISSIONS, current_admission, field_read_allowed, occupancy_read_allowed
from rehab.nursing_rules import keyword,date_value

CARE_SETTINGS=("Outpatient","Inpatient","Bedside")
ORDER_STATES=("Draft","Pending Review","Awaiting Signature","Authorized","Rejected","Cancelled")


@frappe.whitelist()
def get_options():
    require_access()
    def people(doctype,field):
        rows=frappe.get_list(doctype,fields=[field],group_by=field,order_by=field,limit_page_length=1000)
        return [{"name":row.get(field),"full_name":frappe.db.get_value("User",row.get(field),"full_name") or row.get(field)} for row in rows if row.get(field)]
    return {"nurses":people("Rehab Nursing Task","assigned_to"),"therapists":people("Rehab Order","assigned_therapist"),
        "can_filter_admission":all(field_read_allowed(*pair) for pair in (("Rehab Order","inpatient_record"),("Patient","inpatient_record"),
            ("Inpatient Record","patient"),("Inpatient Record","company"))),"can_filter_bed":occupancy_read_allowed()}


def scoped_filters(patient=None,company=None,department=None,therapy_type=None,staff=None,care_setting=None,order=False):
    filters=[]
    for key,doctype,value in (("patient","Patient",patient),("company","Company",company),
        ("clinical_department" if order else "department","Medical Department",department),("therapy_type","Therapy Type",therapy_type)):
        if value is not None and value!="":
            value=rule(validate_note,value,key,required=True,maximum=140)
            if not _visible_link(doctype,value):frappe.throw("无权使用所选患者、机构、科室或项目筛选条件。",frappe.PermissionError)
            filters.append([key,"=",value])
    if care_setting is not None and care_setting!="":
        if care_setting not in CARE_SETTINGS:frappe.throw("就诊场景无效。")
        filters.append(["care_setting","=",care_setting])
    if staff is not None and staff!="":
        staff=rule(validate_note,staff,"执行人账号",required=True,maximum=140)
        filters.append(["assigned_therapist" if order else "assigned_to","=",staff])
    return filters


def date_filters(field,start=None,end=None):
    start=rule(date_value,start,"开始日期");end=rule(date_value,end,"结束日期")
    if not (start or end):return []
    if start and end and end<start:frappe.throw("结束日期不能早于开始日期。")
    filters=[]
    if start:filters.append([field,">=",str(start)+(" 00:00:00" if field=="due_at" else "")])
    if end:filters.append([field,"<",str(end+timedelta(days=1))+(" 00:00:00" if field=="due_at" else "")])
    return filters


def search_filters(doctype,text):
    text=rule(keyword,text)
    return [[doctype,key,"like","%"+text+"%"] for key in ("name","patient_name","therapy_type",*([] if doctype=="Rehab Order" else ["rehab_order"]))] if text else None


def admission_query(admission=None,bed=None,fields=None):
    if not all(field_read_allowed(*pair) for pair in (("Rehab Order","inpatient_record"),("Patient","inpatient_record"),
        ("Inpatient Record","patient"),("Inpatient Record","company"))):
        frappe.throw("当前账号无住院记录筛选权限。",frappe.PermissionError)
    filters={"status":["in",ACTIVE_ADMISSIONS],"docstatus":["!=",2]}
    if admission:filters['name']=rule(validate_note,admission,"住院号",required=True,maximum=140)
    ip=frappe.qb.DocType("Inpatient Record")
    query=frappe.get_list("Inpatient Record",filters=filters,fields=fields or ["name"],run=False,limit_page_length=0,order_by=None)
    current=frappe.get_list("Patient",filters={"inpatient_record":["is","set"]},fields=["inpatient_record"],run=False,limit_page_length=0,order_by=None)
    order=frappe.qb.DocType("Rehab Order")
    query=query.where(ip.name.isin(current)&(ip.company==order.company)&(ip.patient==order.patient))
    if bed:
        if not occupancy_read_allowed():frappe.throw("当前账号无床位字段筛选权限。",frappe.PermissionError)
        pattern="%"+rule(keyword,bed)+"%"
        occupancy=frappe.qb.DocType("Inpatient Occupancy");unit=frappe.qb.DocType("Healthcare Service Unit")
        match=occupancy.service_unit.like(pattern)
        if frappe.has_permission("Healthcare Service Unit","read"):
            units=frappe.get_list("Healthcare Service Unit",or_filters=[["name","like",pattern],["healthcare_service_unit_name","like",pattern]],fields=["name"],run=False,limit_page_length=0,order_by=None)
            match|=occupancy.service_unit.isin(units)
        now=now_datetime()
        occupied=(frappe.qb.from_(occupancy).select(occupancy.parent).where((occupancy.parenttype=="Inpatient Record")
            &(occupancy.parentfield=="inpatient_occupancies")&(occupancy.left==0)
            &((occupancy.transferred_for_procedure==0)|occupancy.transferred_for_procedure.isnull())&(occupancy.check_in<=now)
            &(occupancy.check_out.isnull()|(occupancy.check_out>now))&match))
        query=query.where(ip.name.isin(occupied))
    return query


@frappe.whitelist()
def get_orders(patient=None,company=None,department=None,therapy_type=None,assigned_to=None,care_setting=None,
               status=None,order_term=None,start_date=None,end_date=None,inpatient_record=None,bed=None,search="",page=1):
    require_access();page=rule(integer,page,"页码")
    if page<1 or page>10000:frappe.throw("页码须为 1 至 10000。")
    filters=scoped_filters(patient,company,department,therapy_type,assigned_to,care_setting,order=True)
    filters+=date_filters("start_date",start_date,end_date)
    if status:
        if status not in ORDER_STATES:frappe.throw("医嘱状态无效。")
        filters.append(["status","=",status])
    if order_term:
        if order_term not in ("Long Term","Temporary","Unclassified"):frappe.throw("医嘱期限筛选无效。")
        filters.append(["order_term","is","not set"] if order_term=="Unclassified" else ["order_term","=",order_term])
    scope=admission_query(inpatient_record,bed) if inpatient_record or bed else None
    legacy_scope=admission_query(inpatient_record,bed,fields=["patient"]) if scope is not None else None
    order=frappe.qb.DocType("Rehab Order")
    def query(fields,start=0,length=0,order_by=None):
        result=frappe.get_list("Rehab Order",filters=filters,or_filters=search_filters("Rehab Order",search),
            fields=fields,limit_start=start,limit_page_length=length,order_by=order_by,run=False)
        if scope is not None:
            match=order.inpatient_record.isin(scope)
            match|=((order.inpatient_record.isnull()|(order.inpatient_record==""))&order.patient.isin(legacy_scope))
            result=result.where(match&order.care_setting.isin(["Inpatient","Bedside"]))
        return result.run(as_dict=True)
    fields=["name","patient","patient_name","company","care_setting","clinical_department","therapy_type","status","order_term",
        "inpatient_record","assigned_therapist","start_date","end_date","frequency","sessions_planned","content_schema"]
    rows=query(fields,(page-1)*30,30,"start_date desc,name asc")
    count=query([{"COUNT":"name","as":"total"}]);total=int(count[0].total) if count else 0
    contexts={}
    for row in rows:
        document=frappe.get_doc("Rehab Order",row.name);document.check_permission("read")
        document.apply_fieldlevel_read_permissions()
        row.update({field:document.get(field) for field in fields})
        key=(row.patient,row.company,row.get("inpatient_record"))
        if row.care_setting in ("Inpatient","Bedside"):
            if key not in contexts:contexts[key]=current_admission(*key)
            row['admission_context']=contexts[key]
        else:row['admission_context']={"state":"outpatient","message":"门诊医嘱。"}
    return {"orders":rows,"total":total,"page":page,"has_more":page*30<total,
        "bed_basis":"住院号/床位筛选只匹配当前在院记录。历史医嘱的原始签署内容保持不变。"}
