"""Reviewable creation and edits across Company and its rehabilitation extension."""

import base64
import io
import json
import re
import secrets
from datetime import date
import frappe
from rehab import organization_directory as O, organization_profiles as P, charge_access as A
from rehab.console import console_companies as C
from rehab.console.console_role_permissions import digest
from rehab.screening_api import atomic

CATEGORIES = (
    "综合医院",
    "康复医院",
    "专科医院",
    "社区卫生服务中心",
    "门诊部",
    "诊所",
    "康复中心",
    "其他",
)
GRADES = (
    "未定级",
    "一级",
    "一级甲等",
    "一级乙等",
    "二级",
    "二级甲等",
    "二级乙等",
    "二级丙等",
    "三级",
    "三级甲等",
    "三级乙等",
    "三级丙等",
)
IMPORTANT = {
    "parent_company",
    "country",
    "default_currency",
    "valuation_method",
    "tax_id",
    "enabled",
    "booking_step",
    "default_medical",
}
PREFIX = "rehab-org-preview:"


def logo(value):
    if value in ("", None):
        return ""
    from PIL import Image

    try:
        if not isinstance(value, str) or len(value) > 720000:
            raise ValueError
        mime, encoded = value.split(",", 1)
        if mime not in ("data:image/png;base64", "data:image/jpeg;base64"):
            raise ValueError
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > 512 * 1024:
            raise ValueError
        with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as img:
            if (
                max(img.size) > 2048
                or img.width * img.height > 4194304
                or getattr(img, "is_animated", False)
            ):
                raise ValueError
            img.thumbnail((192, 192))
            clean = img.convert("RGBA")
            clean.info.clear()
            stream = io.BytesIO()
            clean.save(stream, format="PNG")
            return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()
    except (
        Image.DecompressionBombError,
        OSError,
        AttributeError,
        TypeError,
        ValueError,
        SyntaxError,
    ):
        A.fail("请上传不超过 512 KB、边长不超过 2048 像素的 PNG 或 JPG 静态图片。")


def extension(data, info, company, visible):
    profile = A.payload(data.get("profile", {}), set(P.PROFILE_KEYS))
    settings = A.payload(data.get("settings", {}), set(P.DEFAULTS))
    nxt = info["profile"].copy()
    for k, v in profile.items():
        nxt[k] = logo(v) if k == "logo" else A.text(v, 300 if k == "address" else 100, empty=True)
    cat = nxt.get("category")
    if cat and cat not in CATEGORIES:
        A.fail("请选择医疗机构类别。")
    if nxt.get("grade") and (cat not in CATEGORIES[:3] or nxt["grade"] not in GRADES):
        A.fail("请核对医疗机构类别和医院等级。")
    if nxt.get("credit_code"):
        nxt["credit_code"] = nxt["credit_code"].upper()
        if not re.fullmatch(r"[0-9A-HJ-NPQRTUWXY]{18}", nxt["credit_code"]):
            A.fail("请核对 18 位统一社会信用代码。")
    if nxt.get("valid_until"):
        try:
            nxt["valid_until"] = date.fromisoformat(nxt["valid_until"]).isoformat()
        except ValueError:
            A.fail("请核对执业许可证有效期。")
        if not nxt.get("license_no"):
            A.fail("填写有效期时请同时填写执业许可证号。")
    config = info["settings"].copy()
    if "enabled" in settings:
        config["enabled"] = A.switch(settings["enabled"])
    if "expiry_days" in settings:
        config["expiry_days"] = A.integer(settings["expiry_days"], 1, 365)
    if "booking_step" in settings:
        config["booking_step"] = A.integer(settings["booking_step"], 1, 60)
        if config["booking_step"] not in (15, 30):
            A.fail("预约建议间隔仅支持 15 或 30 分钟。")
    if "default_medical" in settings:
        value = A.text(settings["default_medical"], empty=True)
        if not company or visible is None or (value and value not in visible):
            A.fail("只能选择当前机构可见且有效的关联科室。", frappe.PermissionError)
        config["default_medical"] = value
    return nxt, config


def blocks(company):
    # No hidden reference, staff name or record count goes into this response.
    checks = [
        ("Rehab Treatment Task", dict(status=["in", ["Scheduled", "Accepted"]]), "未结束治疗预约"),
        ("Rehab Assessment Task", dict(status=["in", ["Assigned", "In Progress"]]), "未完成评估"),
        ("Rehab Patient Episode", dict(status="Active"), "进行中的疗程"),
        (
            "Rehab Order",
            dict(
                status=["in", ["Pending Review", "Awaiting Signature", "Authorized"]],
                end_date=[">=", frappe.utils.today()],
            ),
            "仍在有效期的医嘱",
        ),
        (
            "Rehab Staff Roster Plan",
            dict(enabled=1, ends_on=[">=", frappe.utils.today()]),
            "有效排班计划",
        ),
        (
            "Rehab Staff Roster Slot",
            dict(enabled=1, ends_at=[">=", frappe.utils.now_datetime()]),
            "未结束的班次",
        ),
    ]
    return [
        label
        for dt, filters, label in checks
        if frappe.db.get_value(
            dt, dict(company=company, docstatus=["!=", 2], **filters), "name", for_update=True
        )
    ]


def difference(before, after):
    changes = []
    for key, value in after.items():
        old = before.get(key)
        if old == value or (old in ("", None) and value in ("", None)):
            continue
        if key == "logo":
            old, value = ["已上传 · " + digest(v)[:8] if v else "" for v in (old, value)]
        changes.append(dict(key=key, before=old, after=value))
    return changes


def prepare(raw, lock=False):
    data = A.payload(
        raw, {"company", "version", "values", "profile", "settings", "reason", "token"}
    )
    company = A.text(data.get("company"), empty=True)
    permissions, meta = C.access(require_read=bool(company))
    doc = None
    visible = None
    old = {}
    impact = {}
    elevated = O.manager()
    if not P.installed():
        A.fail("机构档案尚未完成初始化。")
    if company:
        doc = C.checked_company(company, lock)
        if not permissions["can_edit"]:
            A.fail("没有机构编辑权限。", frappe.PermissionError)
        doc.check_permission("write")
        info = P.snapshot(company, lock)
        if data.get("version") != O.version(doc, info):
            A.fail("机构资料已变化，请刷新后重新核对。", frappe.TimestampMismatchError)
        if elevated:
            summary = O.describe(doc.as_dict(), info, *O.source({company}))
            visible = summary["medical"]
            impact = dict(
                departments=summary["departments"],
                staff=summary["staff"],
                medical=len(visible) if visible is not None else None,
            )
    else:
        if not permissions["can_create"]:
            A.fail("没有新增机构权限。", frappe.PermissionError)
        info = dict(profile={}, settings=P.DEFAULTS.copy())
    values = data.get("values", {})
    if not isinstance(values, dict):
        A.fail("请核对机构表单。")
    native = C.values_of(data, permissions, meta, doc) if values else {}
    if not doc:
        for k in ("company_name", "abbr", "country", "default_currency"):
            if k in permissions["create_fields"] and not native.get(k):
                A.fail("请完整填写机构名称、简称、国家及币种。")
        for key in ("company_name", "abbr"):
            if native.get(key) and frappe.db.exists("Company", {key: native[key]}):
                A.fail("机构名称或简称已被使用，请重新核对。")
    else:
        if set(native) - set(permissions["read_fields"]):
            A.fail("含不可核对的字段。", frappe.PermissionError)
        old = {k: doc.get(k) for k in native}
        if native.get("parent_company") == company:
            A.fail("不能将本机构设为上级。")
    if (data.get("profile") or data.get("settings")) and not elevated:
        A.fail("没有医疗机构配置权限。", frappe.PermissionError)
    profile, settings = extension(data, info, company, visible)
    changes = difference(
        {**old, **info["profile"], **info["settings"]}, {**native, **profile, **settings}
    )
    if not changes:
        A.fail("资料没有变化。")
    blocked = []
    if not settings["enabled"] and info["settings"]["enabled"]:
        if not company:
            A.fail("新增机构应先启用。")
        blocked = blocks(company)
    reason = A.text(data.get("reason"), 200)
    key = digest(
        [
            frappe.session.user,
            frappe.session.sid,
            company,
            data.get("version"),
            profile,
            settings,
            native,
            reason,
            impact,
            blocked,
            changes,
        ]
    )
    return frappe._dict(
        doc=doc,
        company=company,
        profile=profile,
        settings=settings,
        native=native,
        reason=reason,
        key=key,
        changes=changes,
        blocked=blocked,
        impact=impact,
    )


@frappe.whitelist(methods=["POST"])
def preview(data):
    result = prepare(data)
    token = secrets.token_hex(32)
    if not result.blocked:
        frappe.cache.set_value(PREFIX + token, result.key, expires_in_sec=300)
    return A.no_store(
        dict(
            token=token if not result.blocked else "",
            changes=[dict(**x, label=P.LABELS[x["key"]]) for x in result.changes],
            high=bool(result.doc and any(c["key"] in IMPORTANT for c in result.changes)),
            impact=result.impact,
            blocked=result.blocked,
        )
    )


@frappe.whitelist(methods=["POST"])
@atomic
def save(data):
    result = prepare(data, True)
    token = A.text((frappe.parse_json(data) if isinstance(data, str) else data).get("token"), 64)
    if (
        result.blocked
        or frappe.cache.get_value(PREFIX + token, use_local_cache=False) != result.key
    ):
        A.fail("资料、权限或影响范围已变化，请重新预览。", frappe.TimestampMismatchError)
    changed = {c["key"] for c in result.changes}
    if result.doc:
        doc = result.doc
        if changed.intersection(P.NATIVE):
            doc.update(result.native)
            doc.save()
    else:
        doc = frappe.new_doc("Company")
        doc.update(result.native)
        doc.insert()
    code = P.ensure(doc.name)
    if not result.doc or changed.intersection(P.PROFILE_KEYS):
        frappe.db.set_value(
            P.PROFILE, code, "profile_json", json.dumps(result.profile, ensure_ascii=False)
        )
    if not result.doc or changed.intersection(P.DEFAULTS):
        frappe.db.set_value(
            P.SETTINGS, code, "settings_json", json.dumps(result.settings, ensure_ascii=False)
        )
    P.record(code, "更新机构" if result.doc else "新增机构", result.reason, result.changes)
    frappe.cache.delete_value(PREFIX + token)
    return A.no_store(dict(name=doc.name, code=code, modified=str(doc.modified)))
