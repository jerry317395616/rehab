"""Verify V1.1 project charge mapping with 50 isolated Frappe records."""

from datetime import timedelta
from decimal import Decimal
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.permissions import add_permission
from frappe.utils import now_datetime

from rehab import billing_v11_api as api, billing_v11_billing as billing
from rehab import billing_v11_catalog as catalog, billing_v11_store as store


SITE = "test_rehab_adminv11_20261106"
COMPANY = "【演示】V11系统管理演练机构"
LABEL = "【演示】清单收费映射"
ROLE = "QA V11 Charge Source Reader"
FIXTURE = Path("/home/zyd/frappe/operations/rehab-discharge-20261102/admin-directories-fixture.json")


def expect_denial(action, phrase):
    point = "qa_" + uuid4().hex[:12]
    frappe.db.savepoint(point)
    try:
        action()
    except (frappe.PermissionError, frappe.ValidationError) as error:
        assert phrase in str(error), str(error)
        frappe.db.rollback(save_point=point)
        frappe.clear_messages()
        return
    raise AssertionError("Expected denial: " + phrase)


def command(action, **data):
    return api.command("catalog." + action, str(uuid4()), dict(company=COMPANY, **data))


def current(record):
    return dict(name=record["name"], expected_modified=str(store.read(record["name"]).modified))


def choose(kind, **data):
    return api.preview("03", "catalog.options", dict(company=COMPANY, kind=kind, **data))


def queue(page=1, **data):
    return api.queue("03", dict(company=COMPANY, **data), page)


def switch(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token = "isolated-checklist-charge-mapping"


def actors():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))["users"]
    if not frappe.db.exists("Role", ROLE):
        frappe.get_doc(dict(doctype="Role", role_name=ROLE, desk_access=1)).insert()
    for doctype in ("Therapy Type", "Company", "Item", "UOM", "Currency", "Medical Department"):
        if not frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": ROLE, "permlevel": 0}):
            add_permission(doctype, ROLE, 0, "read")
    author = fixture["admin"]["user"]
    frappe.get_doc("User", author).add_roles(ROLE, "Rehab Price Administrator")
    results = [author, fixture["ordinary"]["user"]]
    for identity, roles in (
        ("reviewer", ["Rehab Price Reviewer"]),
        ("clinical", ["Rehab Price Clinical Reviewer", "Rehab Clinical Reviewer"]),
        ("billing", ["Rehab Billing Clerk"]),
    ):
        user = f"v11-checklist-charge-{identity}@example.invalid"
        if not frappe.db.exists("User", user):
            frappe.get_doc(dict(doctype="User", email=user, first_name=LABEL + identity,
                                user_type="System User", send_welcome_email=0)).insert()
        frappe.get_doc("User", user).add_roles(ROLE, *roles)
        results.append(user)
    frappe.clear_cache()
    return results


def fixture_rows():
    now = now_datetime()
    groups = ("关节活动训练", "平衡训练", "步态训练", "上肢作业训练", "日常生活训练",
              "吞咽训练", "呼吸训练", "耐力训练", "针刺治疗", "手法推拿")
    currency = frappe.db.get_value("Company", COMPANY, "default_currency")
    rows = []
    for number in range(1, 51):
        label = f"{LABEL}{groups[(number - 1) // 5]} {number:02d}"
        code = f"V11-QA-CHARGE-{number:02d}"
        doc = frappe.get_doc(dict(doctype="Therapy Type", therapy_type=label, item_code=code,
                                  item_name=label, item_group="Services", default_duration=30,
                                  is_billable=1, rate=0)).insert()
        item = frappe.get_doc("Item", doc.item)
        source = dict(code=code, label=label, native_item=item.name, uom=item.stock_uom,
                      rate=str(40 + number * 2), currency=currency, amount_precision=2,
                      rounding="HALF_UP", source_version="V11-QA-CHARGE-1",
                      effective_from=str(now - timedelta(days=1)), effective_to="", disabled=False)
        rows.append((doc.name, source))
    return rows


def run():
    author, ordinary, reviewer, clinical, clerk = actors()
    rows = fixture_rows()
    first_project, first_source = rows[0]
    second_project = rows[1][0]
    active_at = now_datetime() + timedelta(minutes=20)
    switch(author)
    source = dict(source_system=LABEL + "隔离HIS适配", source_receipt="V11-QA-CHARGE-RECEIPT",
                  version="V11-QA-CHARGE-1", rows=[row for _, row in rows])
    with patch.object(catalog, "provider", return_value=lambda **kwargs: source):
        preview = command("import_preview")
        assert preview["content"]["counts"]["Ready"] == 50
        imported = command("import_confirm", **current(preview), confirmed=True)
    catalog_rows = {row["row"]["code"]: row["record"] for row in imported["content"]["rows"]}
    assert imported["content"]["counts"] == {"Completed": 50, "Failed": 0, "Duplicate": 0}
    assert [r["value"] for r in choose("catalog", therapy_type=first_project)] == [catalog_rows[first_source["code"]]]
    assert first_project in {r["value"] for r in choose("therapy", selected=first_project, search="不匹配", billable_only=True)}

    drafts = []
    for number, (project, row) in enumerate(rows, 1):
        data = dict(therapy_type=project, category="TCM" if number > 40 else "Rehab",
                    catalog_record=catalog_rows[row["code"]], source_unit=row["uom"],
                    units_per_charge=str(1 + number % 3), valid_from=str(active_at),
                    reason=LABEL + "核对执行记录的实际数量和计费单位")
        draft = command("mapping_save", **data)
        if number == 1:
            wrong_catalog = dict(data, catalog_record=catalog_rows[rows[1][1]["code"]])
            expect_denial(lambda: command("mapping_save", **wrong_catalog), "物料关联不一致")
            draft = command("mapping_save", **dict(data, **current(draft), reason=LABEL + "已核对数量"))
            scratch = command("mapping_save", **data)
            switch(reviewer)
            expect_denial(lambda: command("mapping_discard", **current(scratch)), "专业岗位")
            switch(author)
            discarded = command("mapping_discard", **current(scratch))
            assert discarded["status"] == "Cancelled" and not discarded["can_edit"]
            assert queue(tab="rehab", therapy_type=project)["total"] == 1
            assert queue(tab="rehab", therapy_type=project, status="Cancelled")["rows"][0]["name"] == scratch["name"]
            assert any(e["action"] == "MappingDiscarded" for e in api.detail("03", scratch["name"])["events"])
            expect_denial(lambda: command("mapping_submit", **current(scratch), reviewer=reviewer), "可编辑版本")
            expect_denial(lambda: catalog.resolve_mapping(COMPANY, project, active_at, "1", row["uom"]), "缺少唯一")
        command("mapping_submit", **current(draft), reviewer=reviewer, clinical_reviewer=clinical)
        if number > 40:
            switch(clinical)
            command("mapping_clinical_review", **current(draft), decision="approve", confirmed=True,
                    reason=LABEL + "中医实际量来源复核")
        switch(reviewer)
        approved = command("mapping_review", **current(draft), decision="approve", confirmed=True,
                           reason=LABEL + "独立审核权威目录及换算规则")
        assert approved["status"] == "Published"
        drafts.append((approved, row, data))
        switch(author)
    expect_denial(lambda: command("mapping_discard", **current(drafts[0][0])), "未发布")
    assert queue(tab="rehab", search="V11-QA-CHARGE-", status="Published")["total"] == 40
    assert queue(tab="tcm", search="V11-QA-CHARGE-", status="Published")["total"] == 10
    assert queue(tab="rehab", therapy_type=first_project)["total"] == 1
    assert queue(tab="rehab", therapy_type=second_project)["rows"][0]["name"] == drafts[1][0]["name"]
    switch(ordinary)
    expect_denial(lambda: queue(tab="rehab", therapy_type=first_project), "权限")
    switch(clerk)
    for record, row, data in drafts:
        quantity = Decimal(data["units_per_charge"]) * 2
        quote = billing.mapping(dict(company=COMPANY, therapy_type=data["therapy_type"],
                                     actual_start=active_at, quantity=quantity, unit=row["uom"], department=""))
        assert quote["mapping"] == record["name"] and quote["catalog_record"] == data["catalog_record"]
        assert Decimal(quote["quantity"]) == 2 and Decimal(quote["amount"]) == Decimal(row["rate"]) * 2
    return dict(site=SITE, company=COMPANY, catalogue=50, published=50, rehabilitation=40,
                traditional_chinese=10, execution_pricing=50, approved=drafts[0][0]["name"],
                project=first_project, charge_code=first_source["code"], discarded=discarded["name"],
                unit=first_source["uom"])


if __name__ == "__main__":
    frappe.init(SITE)
    frappe.connect()
    assert frappe.conf.db_name == SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    try:
        switch("Administrator")
        result = run()
        frappe.db.commit()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception:
        frappe.db.rollback()
        raise
    finally:
        frappe.destroy()
