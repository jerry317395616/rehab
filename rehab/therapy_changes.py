"""One read-only preview and transactional confirmation for form edits and spreadsheets."""

import secrets
import frappe
from rehab import therapy_catalog as T, therapy_center as center, charge_access as A
from rehab import booking_settings as B, charge_workbook as X
from rehab.screening_api import atomic
from rehab.console.console_role_permissions import digest

PREFIX = "rehab-therapy-preview:"
HEADERS = dict(
    code="治疗项目编码",
    label="治疗项目名称",
    category="分类名称",
    duration="默认时长（分钟）",
    company="机构",
    department="执行科室",
    scenes="适用场景",
    orders="关联医嘱编码",
)
MODES = dict(
    create=("label", "category", "duration", "company", "department", "scenes", "orders"),
    link=("code", "orders"),
    adjust=("code", "duration", "company", "department", "scenes"),
)
SCENES = dict(
    门诊="rehab_allow_outpatient", 住院="rehab_allow_inpatient", 床旁="rehab_allow_bedside"
)


def check(mode):
    A.require(T.TYPE, "read")
    if mode not in MODES:
        A.fail("请选择导入类型。")
    A.require(T.TYPE, "create" if mode == "create" else "write")


def lookup(dt, field, value, label):
    if field not in A.fields(dt, [field]):
        A.fail("没有" + label + "字段权限。", frappe.PermissionError)
    rows = A.query(dt, fields=["name"], filters={field: A.text(value)}, limit=2)
    if len(rows) != 1:
        A.fail(label + "不存在、重复或无权读取。")
    return A.checked(dt, rows[0].name)


def parts(raw):
    return [
        k.strip()
        for k in A.text(raw, 1800).replace("，", ",").replace("、", ",").split(",")
        if k.strip()
    ]


def spreadsheet(mode, raw):
    row = A.payload(raw, (*MODES[mode], "line"))
    values = {}
    action = dict(values=values)
    if mode == "create":
        values.update(
            rehab_display_label=A.text(row.get("label"), 100),
            rehab_project_kind="Treatment",
            rehab_requires_therapist=1,
            rehab_booking_required=1,
        )
        if row.get("category"):
            values["rehab_category_ref"] = lookup(
                T.P.CATEGORY, "category_name", row["category"], "分类"
            ).name
    else:
        old = lookup(T.TYPE, "rehab_treatment_code", row.get("code"), "治疗项目")
        action.update(name=old.name, modified=str(old.modified))
    if row.get("duration") or mode == "create":
        try:
            values["default_duration"] = A.integer(row.get("duration"), 1, 1440)
        except frappe.ValidationError:
            A.fail("默认时长须为 1 至 1440 分钟的整数。")
    if row.get("scenes") or mode == "create":
        scenes = parts(row.get("scenes") or "门诊")
        if not scenes or set(scenes) - set(SCENES):
            A.fail("场景使用门诊、住院、床旁，多项用逗号分隔。")
        values.update({field: int(k in scenes) for k, field in SCENES.items()})
    if row.get("company") and not row.get("department"):
        A.fail("指定机构时请填写执行科室。")
    if row.get("department"):
        ds = [] if mode == "create" else list(old.rehab_departments)
        if mode != "create" and T.child_rows(old, "rehab_departments")[1]:
            A.fail("存在受限科室，无法追加。")
        values["rehab_departments"] = [{"name": d.name} for d in ds] + [
            dict(
                company=row.get("company") or "",
                department=row["department"],
                is_default=int(not ds),
            )
        ]
    if row.get("orders") or mode == "link":
        names = [
            lookup(center.W.ORDER, "code", code, "医嘱编码").name
            for code in parts(row.get("orders"))
        ]
        if not names:
            A.fail("请填写医嘱项目编码。")
        prior = [] if mode == "create" else list(old.rehab_order_items)
        if prior and T.child_rows(old, "rehab_order_items")[1]:
            A.fail("存在受限医嘱，无法追加。")
        values["rehab_order_items"] = [{"name": r.name} for r in prior] + [
            dict(order_item=n) for n in names
        ]
    if not values:
        A.fail("未填写要调整的字段。")
    return action


def diff(doc, old, fields, booking):
    result = []
    for field in fields:
        if old and not T.changed(doc, old, field):
            continue

        def show(d):
            if d is None:
                return "—"
            if field in T.TABLES:
                return (
                    "、".join(" / ".join(str(x) for x in item if x) for item in T.members(d, field))
                    or "无"
                )
            if d.meta.get_field(field).fieldtype == "Check":
                return "是" if d.get(field) else "否"
            value = d.get(field)
            labels = {
                "Treatment": "治疗",
                "Assessment": "评估",
                "Serial": "串行",
                "Parallel": "并行",
                "Equipment": "设备",
                "Personnel": "人员",
                "Any": "任一",
                "All": "全部",
                "Rehab Therapist": "康复治疗师",
                "Rehab Physician": "兼具康复医师岗位",
                "Rehab Nurse": "兼具护理授权",
            }
            if field in (*T.D.CHOICES, "rehab_project_kind", "rehab_equipment_mode"):
                return labels.get(value, value or "—")
            return str(value if value not in (None, "") else "—")[:150]

        result.append(
            dict(
                label="默认时长（分钟）"
                if field == "default_duration"
                else doc.meta.get_field(field).label or field,
                before=show(old),
                after=show(doc),
            )
        )
    if booking:

        def describe(d):
            if d is None:
                return "—"
            group = "单人"
            if d.rehab_group_enabled:
                group = f"团体上限 {d.rehab_group_capacity} 人 · " + (
                    "共用设备" if d.rehab_group_equipment_mode == "Shared" else "独立设备"
                )
            parts = [group, "仅固定时段" if d.rehab_fixed_slots_only else "按排班"]
            for r in d.rehab_fixed_slots or []:
                slot = B.R.slot(r)
                parts.append(
                    f"{r.company} / {r.department} 周{'一二三四五六日'[int(r.weekday)]} {slot['starts_at']:%H:%M}–{slot['ends_at']:%H:%M} {r.valid_from} 至 {r.valid_to} {r.room or ''} {r.assigned_to or ''} {'启用' if slot['enabled'] else '停用'}"
                )
            return " · ".join(parts)

        result.append(dict(label="预约规则", before=describe(old), after=describe(doc)))
    return result


def prepare_one(action, lock):
    raw = A.payload(action, ("name", "modified", "values", "booking")).copy()
    if not isinstance(raw.get("values"), dict):
        A.fail("请核对治疗项目资料。")
    booking = raw.pop("booking", None)
    doc = T.prepare_treatment(raw, preview=not lock)
    old = None if doc.is_new() else frappe.get_doc(T.TYPE, doc.name)
    doc._doc_before_save = old
    rights = T.permissions(doc)
    fields = A.payload(raw["values"], rights["write_fields"])
    if set(fields) - set(rights["read_fields"]):
        A.fail("无法核对不可读字段。", frappe.PermissionError)
    if "rehab_display_label" not in rights["read_fields"]:
        A.fail("未获得治疗项目名称查看权限。", frappe.PermissionError)
    if not old and fields.get("rehab_treatment_code"):
        A.fail("新增项目编码由系统生成。")
    for field in set(fields) & set(T.TABLES):
        if old and T.child_rows(old, field)[1]:
            A.fail("包含不可见关联，不能覆盖。", frappe.PermissionError)
        if not set(rights["child_write_fields"][field]) <= set(rights["child_read_fields"][field]):
            A.fail("关联字段不可核对。", frappe.PermissionError)
    if booking is not None:
        B.apply_settings(doc, booking)
        for slot in doc.rehab_fixed_slots:
            slot.enabled = A.switch(slot.enabled)
            if (
                slot.enabled
                and doc.rehab_fixed_slots_only
                and doc.rehab_departments
                and not any(
                    d.department == slot.department and (not d.company or d.company == slot.company)
                    for d in doc.rehab_departments
                )
            ):
                A.fail("固定时段的机构和科室必须在项目执行范围内。")
    with T.writing():
        T.validate(doc)
        if booking is not None:
            B.validate(doc)
    if not old or T.changed(doc, old, "rehab_display_label"):
        cond = {"rehab_display_label": doc.rehab_display_label}
        if old:
            cond["name"] = ["!=", doc.name]
        if frappe.db.get_value(T.TYPE, cond, "name", for_update=lock) or (
            not old and frappe.db.exists(T.TYPE, doc.rehab_display_label)
        ):
            A.fail("治疗项目名称已存在，请核对后修改名称。")
    errors = []
    if "rehab_category_ref" in rights["read_fields"] and not doc.rehab_category_ref:
        errors.append("未分类")
    if "rehab_departments" in rights["read_fields"] and not doc.rehab_departments:
        errors.append("执行科室沿用就诊科室")
    if (
        "rehab_order_items" in rights["read_fields"]
        and not doc.rehab_order_items
        and doc.rehab_project_kind == "Treatment"
    ):
        errors.append("未关联医嘱，医生无法从该项目开单")
    if booking and doc.rehab_group_enabled and int(doc.rehab_group_capacity) < 2:
        A.fail("启用团体预约时上限至少为 2 人。")
    if doc.rehab_fixed_slots_only and (
        booking or set(fields).intersection(("default_duration", *T.DURATION_RANGE))
    ):
        B.field_access("read")
        from datetime import datetime, date

        for slot in doc.rehab_fixed_slots:
            row = B.R.slot(slot)
            mins = (
                datetime.combine(date.min, row["ends_at"])
                - datetime.combine(date.min, row["starts_at"])
            ).total_seconds() / 60
            if row["enabled"] and not (
                int(doc.rehab_duration_min or doc.default_duration)
                <= mins
                <= int(doc.rehab_duration_max or doc.default_duration)
            ):
                A.fail("启用的固定时段长度须与项目允许时长一致。")
    links = [
        r.order_item
        for r in doc.rehab_order_items
        if "rehab_order_items" in rights["read_fields"]
        and "order_item" in rights["child_read_fields"]["rehab_order_items"]
        and T.source_visible(center.W.ORDER, r.order_item)
    ]
    quote = center.quote(links, "", frappe.utils.today())
    if (
        "rehab_default_order_item" in fields
        and doc.rehab_default_order_item
        and not quote.get(doc.rehab_default_order_item, {}).get("usable")
    ):
        A.fail("首选医嘱不符合治疗开单条件或缺少读取权限。")
    diag = dict(rehab_order_items=[{"order_item": k} for k in links])
    center.diagnostics(diag, quote)
    errors += diag["fees"] + diag["config"]
    changes = diff(doc, old, fields, booking)
    if old and not changes:
        A.fail("没有需要保存的变更。")
    return doc, dict(
        label=doc.rehab_display_label,
        changes=changes,
        notes=errors,
        impact=center.impact(doc.name) if old else None,
    )


def prepare(data, lock=False):
    data = A.payload(data, ("mode", "rows", "token"))
    mode = A.text(data.get("mode"))
    A.require(T.TYPE, "read")
    rows = data.get("rows")
    if mode != "form":
        check(mode)
    if not isinstance(rows, list) or not 1 <= len(rows) <= (1 if mode == "form" else 100):
        A.fail("请核对提交行数。")
    if lock:
        frappe.db.get_value("User", frappe.session.user, "name", for_update=True)
    docs = []
    review = []
    seen = set()
    versions = []
    for index, row in enumerate(rows, 2):
        result = dict(index=(row.get("line") or index) if isinstance(row, dict) else index)
        try:
            action = row if mode == "form" else spreadsheet(mode, row)
            doc, detail = prepare_one(action, lock)
            key = (action.get("name") or doc.rehab_display_label).casefold()
            if key in seen:
                A.fail("同一批次项目重复，请合并为一行。")
            seen.add(key)
            docs.append(doc)
            versions.append(action.get("modified"))
            result.update(detail)
        except frappe.PermissionError:
            result["error"] = "无权维护该项目、关联或字段"
        except frappe.DoesNotExistError:
            result["error"] = "找不到项目或关联资料"
        except frappe.TimestampMismatchError:
            result["error"] = "项目已经变化，请关闭后重新打开。"
        except (frappe.ValidationError, ValueError) as e:
            result["error"] = str(e)[:240]
        review.append(result)
    stamp = (
        digest([frappe.session.user, frappe.session.sid, mode, rows, versions, review])
        if len(docs) == len(rows)
        else ""
    )
    return docs, review, stamp


@frappe.whitelist(methods=["POST"])
def preview(data):
    docs, review, stamp = prepare(data)
    token = secrets.token_hex(32) if stamp else ""
    if token:
        frappe.cache.set_value(PREFIX + token, stamp, expires_in_sec=300)
    return A.no_store(dict(token=token, rows=review, count=len(docs)))


@frappe.whitelist(methods=["POST"])
@atomic
def confirm(data):
    data = A.payload(data, ("mode", "rows", "token"))
    token = A.text(data.get("token"), 64)
    docs, review, stamp = prepare(data, True)
    if not stamp or frappe.cache.get_value(PREFIX + token, use_local_cache=False) != stamp:
        A.fail("预览已过期或项目资料已变化，请重新核对。", frappe.TimestampMismatchError)
    names = []
    for doc, row in zip(docs, review):
        names.append(T.persist(doc, "、".join(c["label"] for c in row["changes"])[:350])["name"])
    frappe.cache.delete_value(PREFIX + token)
    return A.no_store(dict(names=names, count=len(names)))


@frappe.whitelist(methods=["POST"])
def download(data):
    data = A.payload(data, ("mode", "filters"))
    mode = A.text(data.get("mode"))
    if mode != "export":
        check(mode)
        return X.workbook(MODES[mode], [], HEADERS, "治疗项目")
    A.require(T.TYPE, "read")
    A.require(T.TYPE, "export")
    filters = A.payload(
        data.get("filters", {}),
        (
            "keyword",
            "department",
            "care_setting",
            "order_item",
            "disabled",
            "focus",
            "branch",
            "price_list",
            "on_date",
        ),
    )
    if filters.get("focus") == "fees":
        A.require("Item Price", "export")
    args = filters.copy()
    opts = {k: args.pop(k) for k in ["focus", "branch", "price_list", "on_date"] if k in args}
    rows, _ = center.directory(args, **opts)
    output = []
    for r in rows:
        output.append(
            dict(
                code=r.get("rehab_treatment_code"),
                label=r.get("rehab_display_label"),
                category=r.get("category_label"),
                duration=r.get("default_duration"),
                scenes="、".join(k for k, v in SCENES.items() if r.get(v)),
                department="、".join(
                    d["department"] for d in r.get("rehab_departments", []) if d.get("department")
                ),
            )
        )
    return X.workbook(
        ("code", "label", "category", "duration", "scenes", "department"),
        output,
        HEADERS,
        "治疗项目",
    )


@frappe.whitelist(methods=["POST"])
def read_file(data):
    data = A.payload(data, ("mode", "file"))
    mode = A.text(data.get("mode"))
    check(mode)
    try:
        rows = X.parse_sheet(data.get("file"), MODES[mode], HEADERS, numbered=True)
    except Exception:
        A.fail("请保留模板表头，最多 100 行，不含宏、公式或外部链接。")
    return A.no_store(dict(rows=rows))
