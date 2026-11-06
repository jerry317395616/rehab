"""Verify equipment type mapping against real planning in the isolated site."""

from datetime import datetime, time, timedelta
import json
from uuid import uuid4

import frappe
from frappe.utils import add_days, getdate, now_datetime, nowdate

from checklist_project_qa_data import SITE, catalog_rows
from rehab import admin_project_api as projects, operations_v13_api as equipment, scheduling_api, workflow
from rehab.optimization_input import InputBuilder, risk_digest
from rehab.project_equipment import TYPE, allowed_categories


LABEL = "【清单验收设备】"
ACTOR = "v11-equipment-catalog-admin@rehab-demo.invalid"


def insert(doctype, **values):
    return frappe.get_doc(dict(doctype=doctype, **values)).insert()


def expect_denial(action, phrase):
    point = "expected_" + uuid4().hex[:10]
    frappe.db.savepoint(point)
    try:
        action()
    except frappe.ValidationError as error:
        assert phrase in str(error), str(error)
        frappe.db.rollback(save_point=point)
        frappe.clear_messages()
        return
    raise AssertionError("Expected denial: " + phrase)


def device_action(source, action, data):
    user = frappe.session.user
    frappe.set_user(ACTOR)
    try:
        return equipment.command("10/01", action, uuid4().hex, source.company, source.clinical_department, data)
    finally:
        frappe.set_user(user)


def seed_mappings(source):
    rows = [row for row in catalog_rows("therapy") if row["code"].startswith("V11-QA-")]
    assert len(rows) == 50
    labels = sorted({row["settings"]["category"] for row in rows})
    categories = {}
    for label in labels:
        name = LABEL + label.removeprefix("【清单验收】")
        categories[label] = frappe.db.exists(TYPE, name) or device_action(
            source, "create_equipment_category", {"label": name},
        )["equipment_category"]
    for row in rows:
        category = categories[row["settings"]["category"]]
        if row["settings"].get("equipment_categories") != [category]:
            projects.save_item(
                "therapy",
                dict(row, settings=dict(row["settings"], equipment_categories=[category])),
                name=row["name"], expected_version=row["version"],
            )
        assert allowed_categories(row["name"]) == {category}
    frappe.db.commit()
    return rows[0], categories


def verify_booking(source, row, categories):
    suffix = uuid4().hex[:8]
    category = categories[row["settings"]["category"]]
    other = next(value for value in categories.values() if value != category)
    plan_day = getdate(add_days(nowdate(), 1))
    start = datetime.combine(plan_day, time(15))
    end = start + timedelta(minutes=20)
    therapist = insert(
        "User", email=f"v11-equipment-{suffix}@example.invalid", first_name=LABEL + "治疗师",
        user_type="System User", send_welcome_email=0,
        roles=[{"role": role} for role in ("Rehab Therapist", "Healthcare User") if frappe.db.exists("Role", role)],
    )
    insert(
        "Rehab Staff Shift", therapist=therapist.name, company=source.company,
        department=source.clinical_department, therapy_type=row["name"], starts_at=start, ends_at=end,
        enabled=1, credential_reference=LABEL + "隔离排程测试资质依据",
    )
    common = dict(company=source.company, department=source.clinical_department, enabled=1)
    room = insert("Rehab Resource", resource_name=LABEL + "场地 " + suffix, resource_type="Room", **common)
    devices = []
    for index, kind in enumerate((category, category, other), 1):
        device = insert("Rehab Resource", resource_name=f"{LABEL}设备 {suffix}-{index}", resource_type="Equipment", **common)
        version = str(device.modified)
        result = device_action(source, "equipment_category", {
            "device": device.name, "equipment_category": kind, "expected_modified": version,
        })
        assert result["equipment_category"] == kind
        devices.append(device.name)

    prescription = dict(
        schema="rehab-prescription-v1", duration_min=10, duration_max=30, period_kind="Calendar",
        period_days=1, period_limit=1, gap_minutes=0, weekdays=list(range(7)), equipment="Required",
        risk=dict(disposition="Clear", assessed_at=str(now_datetime()),
                  checks=[dict(key="qa_equipment_type", label=LABEL + "测试风险", result="Clear", finding="")],
                  precautions=LABEL + "仅排程测试，不进行临床执行或计费"),
    )
    order = insert(
        "Rehab Order", patient=source.patient, company=source.company, clinical_department=source.clinical_department,
        clinical_reviewer="Administrator", care_setting="Outpatient", therapy_type=row["name"],
        start_date=plan_day, end_date=plan_day, sessions_planned=1, frequency=LABEL + "一次",
        clinical_notes=LABEL + "隔离测试", prescription_json=json.dumps(prescription, ensure_ascii=False),
    )
    workflow.submit_order(order.name)
    order.reload()
    choices = {entry.name for entry in scheduling_api.get_planning_options(order.name)["resources"]}
    assert {*devices[:2], room.name} <= choices and devices[2] not in choices

    request = dict(rehab_order=order.name, count=1, duration=20, need_equipment=True,
                   risk_digest=risk_digest(order), rooms=[room.name], equipment=[])
    solver = InputBuilder([request], dict(starts_on=str(plan_day), ends_on=str(plan_day)))
    _, candidates = solver.resource_pool(request, order)
    assert {item.name for item in candidates} == set(devices[:2])

    def schedule(device):
        return scheduling_api.schedule(
            order.name, therapist.name, str(start), str(end), room.name,
            equipment=device, risk_acknowledged=1, request_id=uuid4().hex,
        )

    expect_denial(lambda: schedule(devices[2]), "设备类型与治疗项目不匹配")
    assert not frappe.db.exists("Rehab Treatment Task", {"rehab_order": order.name})
    task = schedule(devices[1])["task"]
    assert task["equipment"] == devices[1] and task["status"] == "Scheduled"
    assert not frappe.db.get_value("Rehab Order", order.name, "signature_verified")
    expect_denial(lambda: frappe.delete_doc(TYPE, category), "设备类型已被治疗项目引用")


def main():
    frappe.init(SITE)
    frappe.connect()
    try:
        if not (frappe.local.site == SITE and frappe.conf.db_name == SITE
                and frappe.conf.pause_scheduler and frappe.conf.mute_emails):
            raise RuntimeError("This check must run on the isolated checklist QA site.")
        frappe.set_user("Administrator")
        if not frappe.db.exists("User", ACTOR):
            insert(
                "User", email=ACTOR, first_name=LABEL + "设备管理者", enabled=1,
                user_type="System User", send_welcome_email=0,
                roles=[{"role": "Rehab Manager"}, {"role": "System Manager"}],
            )
        source = frappe.get_all("Rehab Order", filters={"patient_name": ["like", "【演示】%"]},
                                fields=["patient", "company", "clinical_department"], limit_page_length=1)[0]
        row, categories = seed_mappings(source)
        verify_booking(source, row, categories)
        frappe.db.rollback()
        print(json.dumps({"project_category_mappings": 50, "equipment_categories": len(categories),
                          "manual_booking": "passed", "optimizer_candidates": "passed",
                          "wrong_type_rejected": True}))
    finally:
        frappe.destroy()


if __name__ == "__main__":
    main()
