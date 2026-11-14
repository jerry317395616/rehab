"""Read-only routing intent from the immutable clinical opening record."""
import json
import frappe
from rehab import charge_access as A


def receiving_team(order):
    key="ip:"+order.inpatient_record if order.inpatient_record else "pe:"+order.patient_encounter if order.patient_encounter else ""
    if not key or not frappe.db.table_exists("Rehab Clinical Workspace"):return None
    names=set()
    rows=frappe.get_all("Rehab Clinical Workspace",filters=dict(kind="OrderDraft",patient=order.patient,company=order.company,encounter_key=key,author=order.requested_by,status="Pending Review"),fields=["content_json"],limit_page_length=201)
    if len(rows)>200:return dict(label="原开立建议需核对")
    for row in rows:
        value=json.loads(row.content_json)
        for result in value.get("native_orders",[]):
            if result.get("name")!=order.name or result.get("action")!="New":continue
            index=result.get("index");items=value.get("items",[])
            if type(index)==int and 0<=index<len(items) and items[index].get("team"):names.add(items[index]["team"])
    if len(names)>1:return dict(label="原开立存在多份建议，需核对")
    if not names:return None
    if not A.can("Rehab Therapy Team","read") or "team_name" not in A.fields("Rehab Therapy Team",("team_name",)):return dict(label="原建议接收组未获读取权限")
    messages=list(frappe.local.message_log or [])
    try:team=A.checked("Rehab Therapy Team",names.pop())
    except frappe.PermissionError:return dict(label="原建议接收组未获读取权限")
    finally:frappe.local.message_log=messages
    return dict(name=team.name,label=team.team_name+("（已停用）" if not team.enabled else ""),enabled=bool(team.enabled))
