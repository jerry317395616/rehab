"""Read-only counts through the deployed menu APIs and their native sources."""
import argparse,json
from collections import Counter
from pathlib import Path

import frappe
from frappe.utils import nowdate


def main():
    frappe.set_user("Administrator")
    from rehab import admin_policy
    companies=frappe.get_all("Company",pluck="name")
    demos=[name for name in companies if "演示" in name or "demo" in name.lower()]
    data={"site":frappe.local.site,"date":nowdate(),"companies":demos,"sources":{},"menus":[]}
    types=["Rehab Order","Rehab Treatment Task","Rehab Assessment Task","Rehab Clinical Workspace",
           "Rehab Treatment Workspace","Rehab Document Workspace","Rehab Billing Workspace",
           "Rehab Operations Workspace","Rehab Specialty Record","Rehab Staff Roster Plan",
           "Rehab Staff Roster Slot","Rehab Optimization Rule","Rehab Therapy Team","Rehab Resource",
           "Rehab Clinical Template","Rehab Acupoint","Rehab Patient Episode","Rehab Referral",
           "Rehab Screening Case","Rehab Followup Task","Rehab Knowledge","Rehab Admin Record"]
    for dt in types:
        if not frappe.db.table_exists(dt):continue
        meta=frappe.get_meta(dt)
        fields=[name for name in ("company","kind","status") if meta.has_field(name)]
        rows=frappe.get_all(dt,fields=fields or ["name"],limit_page_length=0)
        grouped=Counter("|".join(str(row.get(name) or "") for name in fields) for row in rows)
        data["sources"][dt]={"count":len(rows),"group_fields":fields,"groups":dict(grouped)}
    ranked=sorted(demos,key=lambda name:frappe.db.count("Rehab Order",{"company":name}),reverse=True)
    company=ranked[0] if ranked else None
    data["clinical_company"]=company
    def check(route,label,fn):
        savepoint="menu_audit_"+route.replace("/","_")
        frappe.db.savepoint(savepoint)
        try:
            value=fn()
            lists={key:len(rows) for key,rows in value.items() if isinstance(rows,list)}
            data["menus"].append(dict(route=route,label=label,total=value.get("total"),lists=lists,
                                      counts=value.get("counts"),ok=True))
        except Exception as error:
            frappe.db.rollback(save_point=savepoint)
            frappe.clear_messages()
            data["menus"].append(dict(route=route,label=label,ok=False,error=str(error)[:300],error_type=type(error).__name__))
    filters=dict(company=company,date=nowdate()) if company else dict(date=nowdate())
    from rehab import clinical_v8_api, treatment_v9_api, document_v10_api, billing_v11_api, operations_v13_api, specialty_v14_api
    for group,api in (("03",clinical_v8_api),("04",treatment_v9_api),("07",document_v10_api),("08",billing_v11_api)):
        for menu,label in api.MODULES.items():
            check(f"{group}/{menu}",label,lambda api=api,menu=menu:api.queue(menu,filters,1))
    for group,count in (("09",4),("10",3)):
        for number in range(1,count+1):
            route=f"{group}/{number:02}"
            check(route,route,lambda route=route:operations_v13_api.queue(route,company))
    for number in range(1,7):
        menu=f"{number:02}"
        check(f"05/{menu}",f"specialty {menu}",lambda menu=menu:specialty_v14_api.queue(menu,dict(company=company),1))
    from rehab import patient_v7_api, admin_api
    check("02/01","患者列表",lambda:patient_v7_api.patients(values={"company":company},page=1))
    check("02/05","临床转介",lambda:patient_v7_api.referrals())
    for module,label in admin_policy.MODULES.items():
        check(f"12/{module}",label,lambda module=module:admin_api.list_records(module,company="【演示】V11系统管理演练机构",
            **(dict(mode="records",kinds=[{"04":"rule","05":"connection","07":"incident"}[module]]) if module in ('04','05','07') else {})))
    from rehab import admin_project_api,admin_team_api,care_template_api,acupoint_dictionary_api,medical_templates,optimization_profile_api,roster_api,roster_detail_api
    check('12/08','治疗组管理',lambda:dict(rows=admin_team_api.directory(company=company)))
    for catalog in ('order','therapy'):
        check('12/'+('09' if catalog=='order' else '10'),catalog,lambda catalog=catalog:admin_project_api.directory(catalog))
    check('12/11','专项字段模板',lambda:care_template_api.directory(company=company))
    check('12/12','穴位字典',lambda:acupoint_dictionary_api.directory('Body',company=company))
    check('12/14','病历模板管理',lambda:medical_templates.directory(company=company))
    check('12/15','排班计划管理',lambda:roster_api.directory(company=company))
    check('12/16','排班明细管理',lambda:roster_detail_api.directory(company=company,starts_on=nowdate(),ends_on=frappe.utils.add_days(nowdate(),14)))
    check('12/17','智能排程规则',lambda:optimization_profile_api.directory(company=company))
    output=Path("/tmp")/('live-menu-data-audit-'+frappe.local.site+'.json')
    output.write_text(frappe.as_json(data,indent=2),encoding="utf-8")
    print(json.dumps(dict(clinical_company=company,companies=demos,menus=data["menus"],output=str(output)),ensure_ascii=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
    args=parser.parse_args();frappe.init(args.site)
    frappe.connect()
    try:main()
    finally:
        frappe.db.rollback()
        frappe.destroy()
