"""Exercise project retirement against real QA orders, packages and group membership."""

import json
from pathlib import Path
from uuid import uuid4

import frappe
from frappe.utils import now_datetime, nowdate

from rehab import admin_project_api as admin, clinical_v8_orders, clinical_v8_plans, project_availability as state
from rehab import protocol_api, treatment_v9_records, workflow

SITE = "test_rehab_adminv11_20261106"
COMPANY = "【演示】康复业务中心"
MARK = "【演示】清单项目停用"
OPERATION = Path("/home/zyd/frappe/operations/rehab-discharge-20261102")


def denied(action, phrase, types=(frappe.ValidationError, frappe.PermissionError)):
    point = "qa_" + uuid4().hex[:12]
    frappe.db.savepoint(point)
    try:
        action()
    except types as error:
        frappe.db.rollback(save_point=point)
        frappe.clear_messages()
        assert phrase in str(error), str(error)
        return
    raise AssertionError("Expected rejection: " + phrase)


def change(project, enabled):
    return admin.set_therapy_availability(project, enabled, str(frappe.db.get_value(state.TYPE, project, "modified")),
                                         MARK + "隔离业务验收")


def new_order(source, project):
    prescription = dict(schema="rehab-prescription-v1", duration_min=10, duration_max=30,
                        period_kind="Calendar", period_days=1, period_limit=1, gap_minutes=0,
                        weekdays=list(range(7)), equipment="Optional",
                        risk=dict(disposition="Clear", assessed_at=str(now_datetime()),
                                  checks=[dict(key="qa_catalog", label=MARK, result="Clear", finding="")],
                                  precautions=MARK + "仅工程验收"))
    return frappe.get_doc(dict(doctype="Rehab Order", patient=source.patient, company=COMPANY,
        clinical_department=source.clinical_department, clinical_reviewer="Administrator", therapy_type=project,
        care_setting="Outpatient", start_date=nowdate(), end_date=nowdate(), sessions_planned=1,
        frequency=MARK, clinical_notes=MARK, prescription_json=json.dumps(prescription, ensure_ascii=False))).insert()


def new_package(project, label):
    return frappe.get_doc(dict(doctype=state.PACKAGE, plan_name=label, item_name=label, item_group="Services",
        link_existing_item=1, linked_item=project.item, therapy_types=[
            dict(therapy_type=project.name, no_of_sessions=1, rate=0, amount=0),
        ])).insert()


def link_packages(term):
    return {row[0] for row in state.package_link(state.PACKAGE, term, "name", 0, 50, {})}


def run():
    source = frappe.get_all("Rehab Order", filters={"company": COMPANY, "patient_name": ["like", "【演示】%"]},
                            fields=["patient", "clinical_department"], limit_page_length=1)[0]
    rows = []
    for index in range(1, 51):
        label = f"{MARK} {index:02d}"
        doc = frappe.get_doc(dict(doctype=state.TYPE, therapy_type=label, item_code=f"V11-QA-RETIRE-{index:02d}",
            item_name=label, item_group="Services", is_billable=1, rate=0, default_duration=20)).insert()
        order = new_order(source, doc.name)
        workflow.submit_order(order.name)
        package = new_package(doc, label)
        item_disabled = frappe.db.get_value("Item", doc.item, "disabled")
        rows.append(dict(project=doc.name, code=doc.item_code, item=doc.item, item_disabled=item_disabled,
                         order=order.name, package=package.name, modified=str(order.reload().modified)))
    first, second = rows[:2]
    assert {row["package"] for row in rows} <= link_packages(MARK)
    groups = admin.combinations()
    group = dict(label=MARK + "组合", enabled=True, projects=[first["project"], second["project"]])
    assert len(groups["groups"]) < 50
    saved = admin.save_combinations(groups["groups"] + [group], groups["version"])
    assert any(g["label"] == group["label"] and g["available"] for g in admin.combinations()["groups"])

    for row in rows:
        result = change(row["project"], False)
        assert not result["enabled"] and not result["native_disabled"]
        assert frappe.db.get_value("Item", row["item"], "disabled") == row["item_disabled"]
        order = frappe.get_doc("Rehab Order", row["order"])
        assert order.status == "Pending Review" and str(order.modified) == row["modified"]
        assert frappe.get_doc(state.PACKAGE, row["package"]).therapy_types[0].therapy_type == row["project"]
    assert not link_packages(MARK)
    assert not {row["project"] for row in rows}.intersection(opt["value"] for opt in admin.options("order"))
    assert not {row["project"] for row in rows}.intersection(
        opt["name"] for opt in clinical_v8_orders.preview("catalog", {})["projects"])
    assert not {row["project"] for row in rows}.intersection(opt["name"] for opt in protocol_api.get_options()["therapies"])
    assert admin.directory("therapy", search=MARK, status="disabled")["total"] == 50
    assert not next(g for g in admin.combinations()["groups"] if g["label"] == group["label"])["available"]
    denied(lambda: admin.save_combinations(saved["groups"] + [dict(group, label=MARK + "新组合")], saved["version"]), "启用中的")
    denied(lambda: new_order(source, first["project"]), "已停用")
    denied(lambda: new_package(frappe.get_doc(state.TYPE, first["project"]), MARK+"禁止选用"), "已停用")
    denied(lambda: protocol_api.validate_links(dict(rule=None, items=[dict(kind="Treatment", therapy_type=first["project"])])), "已停用")
    denied(lambda: clinical_v8_plans.normalize_plan(dict(title=MARK, items=[dict(therapy_type=first["project"])])), "已停用")
    old = frappe.get_doc("Rehab Order", first["order"])
    digest = old.order_digest
    workflow.review_order(old.name, "accept", MARK + "核对历史")
    old.reload()
    assert old.status == "Awaiting Signature" and old.order_digest == digest

    case = json.loads((OPERATION / "checklist-tcm-record-data.json").read_text(encoding="utf-8"))
    historical = treatment_v9_records.detail(case["task"])
    project = historical["task"]["therapy_type"]
    assert change(project, False)["enabled"] is False
    kept = treatment_v9_records.detail(case["task"])
    assert kept["records"] == historical["records"] and kept["execution"] == historical["execution"]
    assert change(project, True)["enabled"] is True
    assert change(first["project"], True)["enabled"] is True
    assert first["package"] in link_packages(MARK)
    assert first["project"] in {row["value"] for row in admin.options("order")}
    assert change(first["project"], False)["enabled"] is False
    assert admin.directory("therapy", search=MARK, status="disabled")["total"] == 50
    return dict(site=SITE, disabled=50, preserved_orders=50, preserved_packages=50, historical_task=case["task"],
                first=first, second=second, mark=MARK, group=group["label"])


if __name__ == "__main__":
    frappe.init(SITE)
    frappe.connect()
    assert frappe.conf.db_name == SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    try:
        frappe.set_user("Administrator")
        data = run()
        frappe.db.commit()
        print(json.dumps(data, ensure_ascii=False, indent=2))
    except Exception:
        frappe.db.rollback()
        raise
    finally:
        frappe.destroy()
