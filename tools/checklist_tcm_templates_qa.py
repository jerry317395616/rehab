"""Exercise the production template API on the isolated checklist site."""

import json
from pathlib import Path
from uuid import uuid4

import frappe

from rehab import care_catalog, care_template_api as api, care_workbench_api
from rehab.care_rules import normalize_answers
from rehab.project_tcm import configured

SITE = "test_rehab_adminv11_20261106"
COMPANY = "【演示】康复业务中心"
MARK = "【演示】清单专项字段"
REVIEWER = "v11-checklist-charge-clinical@example.invalid"
OPERATION = Path("/home/zyd/frappe/operations/rehab-discharge-20261102")


def denied(action, phrase, errors=(frappe.PermissionError, frappe.ValidationError)):
    point = "qa_" + uuid4().hex[:12]
    frappe.db.savepoint(point)
    try:
        action()
    except errors as error:
        frappe.db.rollback(save_point=point)
        frappe.clear_messages()
        assert phrase in str(error), str(error)
        return
    raise AssertionError("Expected rejection: " + phrase)


def switch(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token = "isolated-checklist-tcm-templates"


def operate(row, action):
    return api.transition(row["name"], row["modified"], action, MARK + "隔离验收")


def payload(project, category, label):
    return dict(company=COMPANY, therapy_type=project, category=category, template_title=label,
                clinical_reference=MARK + "医院未审核的演示字段仅供工程测试",
                form_fields=[
                    dict(field_label="器具及规格", value_type="Text", is_required=1),
                    dict(field_label="治疗手法", value_type="Text", is_required=1),
                    dict(field_label="用药及处方依据", value_type="Text"),
                    dict(field_label="实际操作时长", value_type="Number", is_required=1, unit="分钟",
                         use_bounds=1, minimum_value=1, maximum_value=120),
                ])


def run():
    users = json.loads((OPERATION / "admin-directories-fixture.json").read_text(encoding="utf-8"))["users"]
    admin = users["admin"]["user"]
    frappe.get_doc("User", admin).add_roles("Rehab Manager")
    frappe.clear_cache(user=admin)
    projects = frappe.get_all("Therapy Type", filters={"item_code": ["like", "V11-QA-TCM-%"]},
                              fields=["name", "item_code"], order_by="item_code asc", limit_page_length=0)
    assert len(projects) == 50
    mappings = configured([r.name for r in projects])
    first = projects[0]
    case = json.loads((OPERATION / "checklist-tcm-labels-data.json").read_text(encoding="utf-8"))
    assert first.name == case["first"]["project"]
    switch(users["ordinary"]["user"])
    denied(api.directory, "可办理模板业务", errors=(frappe.PermissionError,))
    switch(admin)
    assert api.options()["can_create"]
    created = []
    for row in projects:
        category = mappings[row.name][COMPANY]
        data = payload(row.name, category, f"{MARK} {row.item_code}")
        draft = api.save(data)
        assert draft["status"] == "Draft" and len(draft["form_fields"]) == 4
        if row.name == first.name:
            denied(lambda: operate(draft, "publish"), "审核角色")
            denied(lambda: api.save(data, draft["name"], "2000-01-01"), "其他人员修改",
                   errors=(frappe.TimestampMismatchError,))
            old = api.save(dict(data, template_title=MARK+"作废样本"))
            discarded = operate(old, "discard")
            assert discarded["status"] == "Discarded"
            assert api.directory(search=MARK+"作废样本")["total"] == 0
            assert api.directory(search=MARK+"作废样本", status="Discarded")["total"] == 1
        switch(REVIEWER)
        assert not api.options()["can_create"]
        published = operate(draft, "publish")
        assert published["status"] == "Published" and not published["can_edit"]
        switch(admin)
        created.append(published)
    assert api.directory(search=MARK, status="Published")["total"] == 50
    assert len(api.directory(search=MARK, status="Published", page=3)["rows"]) == 10

    first_template = created[0]
    source = care_catalog.effective_template(COMPANY, first.name, "TCM")
    old_digest = source.schema_digest
    assert source.name == first_template["name"]
    denied(lambda: api.save(first_template, first_template["name"], first_template["modified"]), "草稿")
    revision = operate(first_template, "clone")
    updated = dict(revision, form_fields=revision["form_fields"][1:] + [
        dict(field_label="治疗后已清点器具", value_type="Check", is_required=1),
        dict(field_label="操作侧别", value_type="Choice", choices="左侧\n右侧", is_required=1),
    ])
    revision = api.save(updated, revision["name"], revision["modified"])
    switch(REVIEWER)
    published = operate(revision, "publish")
    assert published["previous_template"] == first_template["name"] and published["status"] == "Published"
    current = care_catalog.effective_template(COMPANY, first.name, "TCM")
    schema = json.loads(current.schema_json)
    assert schema["category_name"] == case["first_label"]
    samples = {"治疗手法": "【演示】仅字段核对", "用药及处方依据": "", "实际操作时长": 15,
               "治疗后已清点器具": 0, "操作侧别": "左侧"}
    answer = normalize_answers(schema, {field["key"]: samples[field["label"]] for field in schema["fields"]}, complete=True)
    assert any(value == 0 for value in answer.values()) and "15" in answer.values()
    prior = frappe.get_doc(api.TEMPLATE, first_template["name"])
    assert prior.status == "Superseded" and prior.schema_digest == old_digest
    switch(frappe.db.get_value("Rehab Treatment Task", case["first"]["task"], "assigned_to"))
    context = care_workbench_api.get_workspace(case["first"]["task"])
    assert context["preview"] and not context["capabilities"]["can_create"]
    assert context["template"]["name"] == current.name and context["schema"] == schema

    switch(REVIEWER)
    withdraw = operate(created[-1], "withdraw")
    assert withdraw["status"] == "Withdrawn"
    assert care_catalog.requires_tcm_record(COMPANY, created[-1]["therapy_type"])
    assert not care_catalog.effective_template(COMPANY, created[-1]["therapy_type"], "TCM")
    switch(admin)
    restore = operate(withdraw, "clone")
    switch(REVIEWER)
    assert operate(restore, "publish")["status"] == "Published"
    assert api.directory(search=MARK, status="Published")["total"] == 50
    return dict(site=SITE, company=COMPANY, published_count=50, project=first.name,
                category=mappings[first.name][COMPANY], category_name=case["first_label"],
                task=case["first"]["task"], code=first.item_code, initial=first_template["name"],
                current=published["name"], mark=MARK, reviewer=REVIEWER)


if __name__ == "__main__":
    frappe.init(SITE)
    frappe.connect()
    assert frappe.conf.db_name == SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    try:
        switch("Administrator")
        data = run()
        frappe.db.commit()
        print(json.dumps(data, ensure_ascii=False, indent=2))
    except Exception:
        frappe.db.rollback()
        raise
    finally:
        frappe.destroy()
