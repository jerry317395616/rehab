"""Populate the isolated V1.1 catalogue acceptance site through the real save APIs."""

import json

import frappe

from rehab import admin_project_api as projects


SITE = "test_rehab_adminv11_20261106"
MARK = "【清单验收】"
CODE = "V11-QA"
SAMPLES = {
    "运动治疗": ("关节活动训练", "坐站转换训练", "站立平衡训练", "步态训练", "抗阻训练"),
    "作业治疗": ("上肢协调训练", "精细抓握训练", "穿衣训练", "进食训练", "日常生活辅助器具训练"),
    "物理因子治疗": ("低频电刺激", "超声治疗", "冷疗", "热疗", "气压治疗"),
    "心肺康复": ("呼吸控制训练", "排痰训练", "呼吸肌训练", "步行耐力训练", "功率车训练"),
    "言语与吞咽": ("构音训练", "语言理解训练", "命名训练", "吞咽功能训练", "口面运动训练"),
    "认知康复": ("持续注意训练", "短时记忆训练", "执行功能训练", "视空间训练", "任务规划训练"),
    "传统康复": ("针刺", "艾灸", "推拿", "拔罐", "耳穴压豆"),
    "儿童康复": ("头控训练", "坐姿控制训练", "爬行训练", "双手协调训练", "感觉运动训练"),
    "假肢与矫形": ("残肢护理训练", "假肢穿戴训练", "假肢步态训练", "矫形器穿戴训练", "压力点检查"),
    "康复评估": ("肌力评估", "关节活动度评估", "平衡评估", "步行能力评估", "日常生活能力评估"),
}


def catalog_rows(catalog, search=MARK, **filters):
    rows = []
    page = 1
    while True:
        result = projects.directory(catalog, search=search, page=page, **filters)
        rows.extend(result["rows"])
        if not result["has_more"]:
            assert len(rows) == result["total"]
            assert len({row["name"] for row in rows}) == len(rows)
            return rows
        page += 1


def seed():
    groups = projects.options("therapy")
    assert groups, "The QA site needs a leaf ERP Item Group."
    therapy_rows = {row["code"]: row for row in catalog_rows("therapy")}
    order_rows = {row["code"]: row for row in catalog_rows("order")}
    expected_therapy, expected_orders = set(), set()
    for family, (category, samples) in enumerate(SAMPLES.items(), 1):
        for number, label in enumerate(samples, 1):
            code = f"{CODE}-{family:02}-{number:02}"
            expected_therapy.add(code)
            expected_orders.add(f"{code}-O")
            therapy = therapy_rows.get(code)
            if not therapy:
                therapy = projects.save_item("therapy", {
                    "code": code, "label": MARK + label, "enabled": True,
                    "item_group": groups[0]["value"], "duration": 15 + number * 5,
                    "description": "隔离验收数据，用于测试项目维护、筛选和医嘱关联。",
                    "settings": {
                        "category": MARK + category, "assessment": category == "康复评估",
                        "requires_therapist": True, "full_participation": True,
                        "therapist_count": 1, "reservation_required": number < 5,
                        "shared_reservation": False, "gap_minutes": 5,
                    },
                })
            order = order_rows.get(f"{code}-O")
            if not order:
                order = projects.save_item("order", {
                    "code": f"{code}-O", "label": MARK + label + "医嘱", "enabled": True,
                    "therapy_type": therapy["name"], "order_term": "Temporary",
                    "sessions": number, "description": "隔离验收数据，用于测试开单默认值。",
                })
            assert order["therapy_type"] == therapy["name"] and therapy["enabled"] and order["enabled"]
    assert expected_therapy <= {row["code"] for row in catalog_rows("therapy", page_size=10)}
    assert expected_orders <= {row["code"] for row in catalog_rows("order", page_size=10)}
    assert len(catalog_rows("therapy", category=MARK + "运动治疗", reservation="yes")) == 4
    assert len(catalog_rows("therapy", category=MARK + "运动治疗", reservation="no")) == 1
    return {"therapy_projects": len(expected_therapy), "linked_order_projects": len(expected_orders)}


def main():
    frappe.init(SITE)
    frappe.connect()
    try:
        if not (
            frappe.local.site == SITE and frappe.conf.db_name == SITE
            and frappe.conf.pause_scheduler and frappe.conf.mute_emails
        ):
            raise RuntimeError("This fixture can only write to the isolated catalogue QA site.")
        frappe.set_user("Administrator")
        result = seed()
        frappe.db.commit()
        print(json.dumps(result, ensure_ascii=False))
    finally:
        frappe.destroy()


if __name__ == "__main__":
    main()
