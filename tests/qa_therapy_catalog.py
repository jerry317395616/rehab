"""Native-permission integration checks. Run only on the isolated QA site."""
# ruff: noqa: E402

import json
import os
from pathlib import Path
import secrets
import sys

OP = Path("/home/zyd/frappe/operations/treatment-catalog-20261112")
BENCH = Path("/home/zyd/frappe/rehab-bench")
os.chdir(BENCH / "sites")
sys.path.insert(0, str(OP / "candidate"))
import frappe
from frappe.permissions import setup_custom_perms, std_rights
from frappe.utils.password import update_password
from rehab import therapy_catalog as T, charge_order_item as O

frappe.init("test_rehab_adminv11_20261106")
frappe.connect()
frappe.set_user("Administrator")
fixture = {
    "prefix": "TCQA-" + secrets.token_hex(4),
    "actors": {},
    "roles": [],
    "treatments": [],
    "orders": [],
    "companies_created": [],
    "checks": [],
}
path = OP / "qa-fixture.json"
assert not path.exists(), "Clean up the prior fixture first"


def record():
    path.write_text(json.dumps(fixture, ensure_ascii=False, default=str))
    path.chmod(0o600)


def passed(label):
    fixture["checks"].append(label)
    record()


def denied(label, call):
    key = "check_" + secrets.token_hex(5)
    frappe.db.savepoint(key)
    try:
        call()
    except frappe.ValidationError, frappe.PermissionError, frappe.TimestampMismatchError:
        passed(label)
    else:
        raise AssertionError(label + " unexpectedly succeeded")
    finally:
        frappe.db.rollback(save_point=key)


try:
    assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
    sources = [
        "Therapy Type",
        "Rehab Order Item",
        "Company",
        "Medical Department",
        "Rehab Equipment Type",
    ]
    fixture["original_perms"] = frappe.get_all(
        "Custom DocPerm", filters={"parent": ["in", sources]}, fields=["*"]
    )
    record()
    for dt in sources:
        setup_custom_perms(dt)
    for actor in ["manager", "reader", "none", "linkless", "scoped"]:
        role = fixture["prefix"] + "-" + actor
        frappe.get_doc(dict(doctype="Role", role_name=role, desk_access=1)).insert()
        fixture["roles"].append(role)
        for dt in sources:
            if actor == "none" or (actor == "linkless" and dt != T.TYPE):
                continue
            rights = dict.fromkeys(std_rights, 0)
            rights.update(read=1, select=1)
            if dt == T.TYPE and actor in ["manager", "linkless", "scoped"]:
                rights.update(create=1, write=1, delete=1)
            frappe.get_doc(
                dict(
                    doctype="Custom DocPerm",
                    parent=dt,
                    parenttype="DocType",
                    parentfield="permissions",
                    role=role,
                    permlevel=0,
                    **rights,
                )
            ).insert(ignore_permissions=True)
        email = fixture["prefix"].lower() + "-" + actor + "@example.test"
        password = secrets.token_urlsafe(30) + "!A9"
        frappe.get_doc(
            dict(
                doctype="User",
                email=email,
                first_name="【测试】治疗目录 " + actor,
                send_welcome_email=0,
                language="zh",
                roles=[dict(role=role)],
            )
        ).insert()
        update_password(email, password)
        fixture["actors"][actor] = dict(user=email, password=password)
        record()
    frappe.clear_cache()
    companies = frappe.get_all("Company", pluck="name", limit=2)
    while len(companies) < 2:
        name = fixture["prefix"] + "-Company" + str(len(companies))
        company = frappe.get_doc(
            dict(
                doctype="Company",
                company_name=name,
                abbr="TQ" + secrets.token_hex(3).upper(),
                country="United States",
                default_currency="USD",
            )
        ).insert()
        companies.append(company.name)
        fixture["companies_created"].append(company.name)
    fixture["companies"] = companies
    department = frappe.get_doc(
        dict(doctype="Medical Department", department=fixture["prefix"] + "-Department")
    ).insert()
    fixture["department"] = department.name
    equipment = frappe.get_doc(
        dict(doctype="Rehab Equipment Type", equipment_type_name=fixture["prefix"] + "-Equipment")
    ).insert()
    fixture["equipment_type"] = equipment.name
    for i in range(2):
        item = O.save_order_item(
            {
                "values": {
                    "code": fixture["prefix"] + "-O" + str(i),
                    "item_name": fixture["prefix"] + "-Order" + str(i),
                    "default_sessions": i + 1,
                    "disabled": 0,
                }
            }
        )
        fixture["orders"].append(item["name"])
        record()
    frappe.db.commit()
    frappe.set_user(fixture["actors"]["manager"]["user"])
    original_items = frappe.db.count("Item")
    original_prices = frappe.db.count("Item Price")
    payload = dict(
        rehab_treatment_code=fixture["prefix"] + "-T1",
        rehab_display_label=fixture["prefix"] + "-Treatment1",
        default_duration=30,
        rehab_requires_therapist=1,
        rehab_requires_equipment=1,
        rehab_gap_minutes=5,
        rehab_order_items=[dict(order_item=value) for value in fixture["orders"]],
        rehab_departments=[dict(company=companies[0], department=department.name, is_default=1)],
        rehab_equipment_types=[dict(equipment_type=equipment.name)],
    )
    created = T.save_treatment({"values": payload})
    fixture["treatments"].append(created["name"])
    record()
    assert (
        frappe.db.count("Item") == original_items
        and frappe.db.count("Item Price") == original_prices
    )
    passed("treatment creation does not create Item or Item Price")
    assert len(T.get_treatment(created["name"])["item"]["rehab_order_items"]) == 2
    assert (
        O.validate_legacy_selection(fixture["orders"][0], created["name"]).name
        == fixture["orders"][0]
    )
    passed("one treatment accepts multiple independent order items")
    second = T.save_treatment(
        {
            "values": dict(
                rehab_treatment_code=fixture["prefix"] + "-T2",
                rehab_display_label=fixture["prefix"] + "-Treatment2",
                default_duration=20,
                rehab_order_items=[dict(order_item=fixture["orders"][0])],
            )
        }
    )
    fixture["treatments"].append(second["name"])
    record()
    assert O.validate_legacy_selection(fixture["orders"][0], second["name"])
    passed("one order item can be explicitly offered by multiple treatments")
    from rehab.admin_project_api import enabled_templates

    options = enabled_templates(set(fixture["treatments"]))
    row = next(row for row in options if row["name"] == fixture["orders"][0])
    assert len(row["therapy_types"]) == 2 and row["therapy_type"] is None
    passed("clinical catalogue requires a choice for multiple matching treatments")
    denied(
        "unmapped order-treatment pair is rejected",
        lambda: O.validate_legacy_selection(fixture["orders"][1], second["name"]),
    )
    denied(
        "duplicate mapping is rejected",
        lambda: T.save_treatment(
            {
                "name": second["name"],
                "modified": second["modified"],
                "values": {
                    "rehab_order_items": [
                        dict(order_item=fixture["orders"][0]),
                        dict(order_item=fixture["orders"][0]),
                    ]
                },
            }
        ),
    )
    denied(
        "foreign child identity is rejected",
        lambda: T.save_treatment(
            {
                "name": second["name"],
                "modified": second["modified"],
                "values": {
                    "rehab_order_items": [
                        {
                            "name": T.get_treatment(created["name"])["item"]["rehab_order_items"][
                                0
                            ]["name"],
                            "order_item": fixture["orders"][0],
                        }
                    ]
                },
            }
        ),
    )
    denied(
        "unsupported billing fields cannot be injected",
        lambda: T.save_treatment(
            {"name": second["name"], "modified": second["modified"], "values": {"is_billable": 1}}
        ),
    )
    denied(
        "stale edits are rejected",
        lambda: T.save_treatment(
            {
                "name": second["name"],
                "modified": "2000-01-01 00:00:00",
                "values": {"rehab_category": "stale"},
            }
        ),
    )
    denied(
        "treatment code is immutable",
        lambda: T.save_treatment(
            {
                "name": second["name"],
                "modified": second["modified"],
                "values": {"rehab_treatment_code": "OTHER-CODE"},
            }
        ),
    )
    doc = frappe.get_doc(T.TYPE, second["name"])
    doc.is_billable = 1
    denied("generic native writes cannot turn execution catalogue into billing", lambda: doc.save())
    frappe.set_user(fixture["actors"]["reader"]["user"])
    assert T.get_treatment(created["name"])["can_edit"] is False
    denied(
        "reader cannot edit",
        lambda: T.save_treatment(
            {
                "name": created["name"],
                "modified": created["modified"],
                "values": {"rehab_category": "forbidden"},
            }
        ),
    )
    denied("reader cannot create", lambda: T.save_treatment({"values": payload}))
    denied(
        "reader cannot delete",
        lambda: T.delete_treatment({"name": second["name"], "modified": second["modified"]}),
    )
    frappe.set_user(fixture["actors"]["none"]["user"])
    denied("unprivileged user cannot read", lambda: T.get_treatment(created["name"]))
    denied("unprivileged user cannot list", lambda: T.get_treatments())
    frappe.set_user(fixture["actors"]["linkless"]["user"])
    ctx = T.get_treatment(created["name"])
    assert ctx["hidden_links"] and not ctx["item"]["rehab_order_items"]
    denied(
        "hidden associations cannot be erased",
        lambda: T.save_treatment(
            {
                "name": created["name"],
                "modified": created["modified"],
                "values": {"rehab_order_items": []},
            }
        ),
    )
    denied("unauthorized link options are denied", lambda: T.search_options("order_item"))
    frappe.set_user("Administrator")
    scope = frappe.get_doc(
        dict(
            doctype="User Permission",
            user=fixture["actors"]["scoped"]["user"],
            allow="Company",
            for_value=companies[0],
            apply_to_all_doctypes=1,
        )
    ).insert()
    fixture["scope"] = scope.name
    frappe.clear_cache()
    frappe.set_user(fixture["actors"]["scoped"]["user"])
    denied(
        "company-restricted user cannot select another company",
        lambda: T.save_treatment(
            {
                "values": {
                    **payload,
                    "rehab_treatment_code": fixture["prefix"] + "-OUT",
                    "rehab_display_label": fixture["prefix"] + "-Outside",
                    "rehab_departments": [
                        dict(company=companies[1], department=department.name, is_default=0)
                    ],
                }
            }
        ),
    )
    frappe.set_user(fixture["actors"]["manager"]["user"])
    stopped = T.save_treatment(
        {
            "name": second["name"],
            "modified": second["modified"],
            "values": {"rehab_catalog_disabled": 1},
        }
    )
    denied(
        "stopped treatment cannot accept new orders",
        lambda: O.validate_legacy_selection(fixture["orders"][0], second["name"]),
    )
    T.save_treatment(
        {
            "name": second["name"],
            "modified": stopped["modified"],
            "values": {"rehab_catalog_disabled": 0},
        }
    )
    assert T.get_treatments(keyword=fixture["prefix"])["total"] == 2
    passed("search and catalogue stop/resume work")
    frappe.db.savepoint("unused_catalogue_lifecycle")
    try:
        temporary = T.save_treatment(
            {
                "values": {
                    "rehab_treatment_code": fixture["prefix"] + "-DELETE",
                    "rehab_display_label": fixture["prefix"] + "-Disposable",
                    "default_duration": 30,
                }
            }
        )
        disabled = frappe.get_doc(T.TYPE, temporary["name"])
        disabled.disabled = 1
        disabled.save()
        edited = T.save_treatment(
            {
                "name": disabled.name,
                "modified": str(disabled.modified),
                "values": {"description": "Synthetic metadata edit while native-disabled"},
            }
        )
        assert frappe.db.get_value(T.TYPE, disabled.name, "disabled") == 1
        passed("native-disabled treatment metadata remains editable without reactivation")
        denied(
            "native disabled state cannot be bypassed",
            lambda: T.save_treatment(
                {
                    "name": disabled.name,
                    "modified": edited["modified"],
                    "values": {"rehab_catalog_disabled": 0},
                }
            ),
        )
        assert T.delete_treatment({"name": disabled.name, "modified": edited["modified"]})[
            "deleted"
        ]
        passed("unused treatment can be deleted")
    finally:
        frappe.db.rollback(save_point="unused_catalogue_lifecycle")
    frappe.db.commit()
    record()
    (OP / "api-check.json").write_text(
        json.dumps({"passed": True, "checks": fixture["checks"]}, ensure_ascii=False, indent=2)
    )
    print(json.dumps({"passed": True, "checks": len(fixture["checks"])}))
finally:
    frappe.db.rollback()
    frappe.destroy()
