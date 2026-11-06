"""Exercise real project bindings, appointments and record display on the muted QA site."""

from datetime import datetime, time, timedelta
import json
from uuid import uuid4

import frappe
from frappe.utils import add_days, getdate, now_datetime, nowdate

from rehab import admin_project_api as projects, care_catalog
from rehab import scheduling_api, treatment_v9_execution, workflow
from rehab.project_tcm import visible_categories


SITE = "test_rehab_adminv11_20261106"
COMPANY = "【演示】康复业务中心"
LABEL = "【演示】清单中医标签"
REVIEWER = "v11-checklist-charge-clinical@example.invalid"
THERAPIST = "v11-checklist-tcm-therapist@example.invalid"
EXAMPLES = (
    ("TCM01", ("肩部针刺", "肘部针刺", "腕部针刺", "腰部针刺", "膝部针刺")),
    ("TCM02", ("肩部推拿", "颈部推拿", "腰部推拿", "手部推拿", "足部推拿")),
    ("TCM03", ("肩背刮痧", "腰背刮痧", "上肢刮痧", "下肢刮痧", "背部砭术")),
    ("TCM04", ("肩背留罐", "腰部留罐", "上背走罐", "背部闪罐", "下背走罐")),
    ("TCM05", ("肩部温灸", "腰部温灸", "膝部温灸", "腹部温灸", "足部温灸")),
    ("TCM06", ("膝部中药湿敷", "肩部中药热熨", "下肢中药熏洗", "手部中药浸洗", "足部中药浸洗")),
    ("TCM07", ("腕部针刀", "肘部针刀", "足部针刀", "肩部针刀")),
    ("TCM08", ("膝关节中医康复手法", "肘关节中医康复手法", "腕关节中医康复手法", "踝关节中医康复手法")),
    ("TCM09", ("肛周中药外洗", "术后中药坐浴", "肛周局部中药敷治", "肛周中药熏洗")),
    ("TCM10", ("八段锦指导", "五禽戏指导", "六字诀指导", "易筋经指导")),
    ("TCM11", ("耳穴压豆", "穴位贴敷", "穴位按摩", "经络拍打")),
)


def switch(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token = "isolated-checklist-tcm-labels"


def insert(doctype, **values):
    return frappe.get_doc(dict(doctype=doctype, **values)).insert()


def expect_denial(action, phrase):
    point = "qa_" + uuid4().hex[:12]
    frappe.db.savepoint(point)
    try:
        action()
    except (frappe.PermissionError, frappe.ValidationError) as error:
        frappe.db.rollback(save_point=point)
        frappe.clear_messages()
        assert phrase in str(error), str(error)
        return
    raise AssertionError("Expected denial: " + phrase)


def template(project, category, label):
    return insert("Rehab Clinical Template", company=COMPANY, therapy_type=project,
                  kind="TCM", category=category, template_title=label + "记录",
                  clinical_reference=LABEL + "仅用于隔离站表单字段演练",
                  form_fields=[dict(field_key="f001", field_label="治疗部位或操作内容",
                                    value_type="Text", is_required=0)])


def publish(form):
    switch(REVIEWER)
    try:
        return care_catalog.publish_template(form.name, str(form.modified), LABEL + "独立审核工程演示模板")
    finally:
        switch("Administrator")


def project_catalog(categories):
    variants = [(title, categories[code]) for code, titles in EXAMPLES for title in titles]
    assert len(variants) == 50
    settings = dict(category="中医治疗", assessment=False, requires_therapist=True,
                    therapist_count=1, full_participation=True, reservation_required=True,
                    shared_reservation=False, departments=[], devices=[], orders=[])
    result = []
    for index, (title, category) in enumerate(variants, 1):
        label = f"{LABEL} {title}"
        code = f"V11-QA-TCM-{index:02d}"
        data = dict(label=label, code=code, enabled=True, item_group="Services", duration=15,
                    settings=dict(settings, tcm_categories=[category]))
        row = projects.save_item("therapy", data)
        assert row["settings"]["tcm_categories"] == [category] and row["tcm_labels"][0]["name"] == category
        if index == 1:
            same_company_other = categories["TCM02"]
            expect_denial(lambda: projects.save_item("therapy", dict(data, settings=dict(settings,
                tcm_categories=[category, same_company_other])), row["name"], row["version"]), "只能绑定一个")
            old = projects.save_item("therapy", dict(data, settings=dict(settings, tcm_categories=[])), row["name"], row["version"])
            assert not old["tcm_labels"]
            row = projects.save_item("therapy", data, row["name"], old["version"])
            wrong = template(row["name"], same_company_other, label + "错误分类对照")
            expect_denial(lambda: publish(wrong), "项目标签一致")
        form = template(row["name"], category, label)
        assert publish(form)["status"] == "Published"
        assert json.loads(frappe.db.get_value(form.doctype, form.name, "schema_json"))["category_name"] == row["tcm_labels"][0]["label"]
        result.append(dict(project=row["name"], label=label, category=category, code=code))
    return result


def appointments(rows):
    demo = frappe.get_all("Rehab Order", filters={"company": COMPANY, "patient_name": ["like", "【演示】%"]},
                          fields=["patient", "clinical_department"], limit_page_length=1)[0]
    day = getdate(add_days(nowdate(), 1))
    room = insert("Rehab Resource", resource_name=LABEL + "隔离排程场地", resource_type="Room",
                  company=COMPANY, department=demo.clinical_department, enabled=1)
    patients = [insert("Patient", first_name=f"{LABEL} 患者 {index}", status="Active",
                       sex=frappe.db.get_value("Patient", demo.patient, "sex")).name for index in range(1, 6)]
    therapists = (THERAPIST, THERAPIST.replace("-therapist@", "-therapist-b@"))
    for index, therapist in enumerate(therapists, 1):
        if not frappe.db.exists("User", therapist):
            insert("User", email=therapist, first_name=f"{LABEL}治疗师 {index}", user_type="System User",
                   send_welcome_email=0, roles=[{"role": "Rehab Therapist"}])
    for index, row in enumerate(rows):
        start = datetime.combine(day, time(7)) + timedelta(minutes=index * 16)
        end = start + timedelta(minutes=15)
        therapist = therapists[index // 25]
        insert("Rehab Staff Shift", therapist=therapist, company=COMPANY, department=demo.clinical_department,
               therapy_type=row["project"], starts_at=start, ends_at=end, enabled=1,
               credential_reference=LABEL + "隔离演练排班")
        prescription = dict(schema="rehab-prescription-v1", duration_min=10, duration_max=20,
            period_kind="Calendar", period_days=1, period_limit=1, gap_minutes=0,
            weekdays=list(range(7)), equipment="Optional",
            risk=dict(disposition="Clear", assessed_at=str(now_datetime()),
                      checks=[dict(key="qa_tcm_label", label=LABEL, result="Clear", finding="")],
                      precautions=LABEL + "仅排程演示"))
        order = insert("Rehab Order", patient=patients[index // 10], company=COMPANY,
                       clinical_department=demo.clinical_department, clinical_reviewer=REVIEWER,
                       care_setting="Outpatient", therapy_type=row["project"], start_date=day, end_date=day,
                       sessions_planned=1, frequency=LABEL + "单次", clinical_notes=LABEL,
                       prescription_json=json.dumps(prescription, ensure_ascii=False))
        workflow.submit_order(order.name)
        task = scheduling_api.schedule(order.name, therapist, str(start), str(end), room.name,
                                       risk_acknowledged=1, request_id=uuid4().hex)["task"]
        assert task["status"] == "Scheduled" and not frappe.db.get_value(order.doctype, order.name, "signature_verified")
        row["task"] = task["name"]
    switch(THERAPIST)
    criteria = dict(date=str(day), scope="mine", view="mine")
    found = treatment_v9_execution.queue(criteria, 1)
    second_page = treatment_v9_execution.queue(criteria, 2)
    tasks = {row["name"]: row for row in found["rows"] + second_page["rows"]}
    assert found["total"] == 25 and len(tasks) == 25
    for row in rows[:25]:
        assert tasks[row["task"]]["tcm"]["category"] == row["category"]
        assert any(p["value"] == row["project"] and " · " in p["label"] for p in found["projects"])
    selected = treatment_v9_execution.queue(dict(criteria, therapy_type=rows[0]["project"]), 1)
    assert selected["total"] == 1 and selected["rows"][0]["name"] == rows[0]["task"]
    switch("Administrator")
    return str(day)


def main():
    frappe.init(SITE)
    frappe.connect()
    assert frappe.conf.db_name == SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    try:
        switch("Administrator")
        names = frappe.get_all("Rehab TCM Category", filters={"company": COMPANY, "enabled": 1},
                               fields=["name", "category_code"], limit_page_length=0)
        categories = {row.category_code: row.name for row in names}
        assert len(categories) >= 11
        rows = project_catalog(categories)
        day = appointments(rows)
        result = dict(site=SITE, company=COMPANY, category_bindings=len(rows), scheduled_tasks=len(rows),
                      date=day, first=rows[0], first_label=visible_categories({rows[0]["category"]})[rows[0]["category"]].category_name)
        frappe.db.commit()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception:
        frappe.db.rollback()
        raise
    finally:
        frappe.destroy()


if __name__ == "__main__":
    main()
