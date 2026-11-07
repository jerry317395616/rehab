"""Read-only source and permission checks for the populated teaching menus."""
import json
from pathlib import Path
import frappe
from frappe.utils import nowdate

SITE="test_rehab_adminv11_20261106"
COMPANY="【演示】康复业务中心"
frappe.init(SITE);frappe.connect()
try:
    from rehab import patient_v7_api as P,treatment_v9_api as T,workbench_v15_api as W,document_v10_api as D
    from rehab.assessment_api import _visible_link
    frappe.set_user("Administrator")
    all_cases=P.screening_queue()
    scoped=P.screening_queue(company=COMPANY)
    assert all_cases["total"]>=50 and scoped["total"]>=50
    assert all(row["company"]==COMPANY for row in scoped["rows"])
    assert all_cases["radar"]["available"] is False
    manager_counts={menu:T.queue(menu,dict(company=COMPANY,date=nowdate()))["total"] for menu in ("03","04","05")}
    assert all(count>=50 for count in manager_counts.values())
    personal=W.personal("Rehab Physician",nowdate(),COMPANY)
    messages=W.inbox(nowdate())
    assert len(personal["rows"])>=50 and len(messages)>=50
    manifest=json.loads(Path("/tmp/REHAB_MENU_DATA_20261107_V1-"+SITE+".json").read_text())["objects"]
    source_count=frappe.db.count("Rehab Assessment Task",dict(company=COMPANY))
    if source_count>2000:
        try:D.queue("01",dict(company=COMPANY))
        except frappe.ValidationError as error:
            assert "超过2000" in str(error)
            frappe.clear_messages()
        else:raise AssertionError("Large-source query did not request a narrower scope")
        documents=D.queue("01",dict(company=COMPANY,patient=manifest["patient-0"]["name"]))
        assert documents["total"]>0
    else:
        documents=D.queue("01",dict(company=COMPANY))
        assert source_count>500 and documents["total"]>=50
    orders=[manifest[f"patient-{index}-order"]["name"] for index in range(60)]
    docs=frappe.get_all("Rehab Order",filters={"name":["in",orders]},fields=["status","signature_verified"])
    assert len(docs)==60 and all(row.status=="Awaiting Signature" and not row.signature_verified for row in docs)
    frappe.set_user("rehab_demo_t1_20261025@example.invalid")
    therapist=P.screening_queue()
    assert all(_visible_link("Company",row["company"]) and _visible_link("Patient",row["patient"]) for row in therapist["rows"])
    forbidden="【演示】V11系统管理演练机构"
    assert not _visible_link("Company",forbidden)
    try:P.screening_queue(company=forbidden)
    except frappe.PermissionError:pass
    else:raise AssertionError("Unrelated institution was accepted")
    frappe.clear_messages();frappe.set_user("Guest")
    try:P.screening_queue()
    except (frappe.AuthenticationError,frappe.PermissionError):pass
    else:raise AssertionError("Guest was accepted")
    print(json.dumps(dict(screening_total=all_cases["total"],company_total=scoped["total"],manager_counts=manager_counts,
        personal_tasks=len(personal["rows"]),internal_messages=len(messages),therapist_visible=therapist["total"],
        document_rows=documents["total"],
        foreign_company_blocked=True,guest_blocked=True,unsigned_orders_retained=len(docs)),ensure_ascii=False))
finally:
    frappe.db.rollback();frappe.destroy()
