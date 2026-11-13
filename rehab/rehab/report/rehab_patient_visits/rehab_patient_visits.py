from rehab.patient_visit_console import get_visits


def execute(filters=None):
    values=dict(filters or {})
    rows=get_visits(**{k:values[k] for k in ("patient","company","department","kind","date_from","date_to") if values.get(k)},page_size=100)
    if rows["total"]>100:
        import frappe
        frappe.throw("请在患者就诊列表分页查看完整记录，或按患者、机构、日期缩小报表范围至100条以内。")
    return [dict(fieldname=k,label=label,fieldtype="Data",width=180) for k,label in (("name","就诊编号"),("patient_name","患者"),("company","机构"),("department","科室"),("date","日期"),("status","状态"))],rows["data"]
