"""Preview and atomically import traceable, unreviewed dictionary entries."""
from rehab.function_access import business_whitelist
import uuid
import hashlib
from pathlib import Path
import frappe

from rehab.acupoint_import_rules import batch_digest, parse_csv
from rehab.assessment_rules import digest
from rehab.care_catalog import require_access, require_company
from rehab.permissions import is_manager
from rehab.scheduling_writes import controlled_write

REFERENCE_FILE = Path(__file__).parent / 'data' / 'acupoint-reference-atlas-20261028.csv'
REFERENCE_SHA256 = '9a107d6329991e388cb8f2a84ebcfb197998ea75e81521e5734b42b2fdd210f9'
REFERENCE_SOURCE = ('AcuAtlas 361-Point Acupuncture Atlas Dataset, https://acupointatlas.com/atlas/; '
                    'CC BY 4.0 https://creativecommons.org/licenses/by/4.0/; '
                    '提取名称、编码和拼音并转换，中文经络名称为人工映射；教学参考，须按医院采用的现行标准逐条审核。')
REFERENCE_VERSION = 'AcuAtlas snapshot 2026-10-28; CSV SHA256 ' + REFERENCE_SHA256
EAR_REFERENCE_FILE = Path(__file__).parent / 'data' / 'ear-reference-acuiq-20261028.csv'
EAR_REFERENCE_SHA256 = 'cf4332cea8443207d94556d5912a5386d4c2987b6ef7b4f64976181fe42d458a'
EAR_REFERENCE_SOURCE = ('AcuiQ auricular point-code crosswalk 1.0.4, https://acuiq.com/data/auricular-crosswalk-v1.json; '
    'CC BY 4.0 https://creativecommons.org/licenses/by/4.0/; 选取带文献出处的部分记录并转换拼音和编码；'
    'LIT 编码标识文献，非国标映射，不含定位，须由临床人员核验原文和医院采用的标准。')
EAR_REFERENCE_VERSION = 'AcuiQ 1.0.4 excerpt; CSV SHA256 ' + EAR_REFERENCE_SHA256


@business_whitelist(methods=['POST'])
def reference():
    """Serve the pinned educational candidate; this never imports or approves it."""
    require_access()
    if not is_manager() or not frappe.has_permission('Rehab Acupoint', 'create'):
        frappe.throw('只有具有字典创建权限的康复管理者可以载入参考资料。', frappe.PermissionError)
    raw = REFERENCE_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != REFERENCE_SHA256:
        frappe.throw('参考资料完整性检查失败，请联系系统管理员。')
    content = raw.decode('utf-8')
    rows = parse_csv(content)
    if len(rows) != 375 or sum(row['entry_kind'] == 'Meridian' for row in rows) != 14 or sum(row['entry_kind'] == 'Body' for row in rows) != 361:
        frappe.throw('参考资料的词条数量不正确，请联系系统管理员。')
    return {'content': content, 'source_reference': REFERENCE_SOURCE, 'source_version': REFERENCE_VERSION,
            'sha256': REFERENCE_SHA256}


@business_whitelist(methods=['POST'])
def ear_reference():
    """Serve a source-qualified literature excerpt as unapproved draft input."""
    require_access()
    if not is_manager() or not frappe.has_permission('Rehab Acupoint', 'create'):
        frappe.throw('只有具有字典创建权限的康复管理者可以载入参考资料。', frappe.PermissionError)
    raw = EAR_REFERENCE_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EAR_REFERENCE_SHA256:
        frappe.throw('耳穴参考资料完整性检查失败，请联系系统管理员。')
    content = raw.decode('utf-8')
    rows = parse_csv(content)
    if len(rows) != 17 or any(row['entry_kind'] != 'Ear' or not row['standard_code'].startswith('LIT:PMC') for row in rows):
        frappe.throw('耳穴参考资料的词条不正确，请联系系统管理员。')
    return {'content': content, 'source_reference': EAR_REFERENCE_SOURCE, 'source_version': EAR_REFERENCE_VERSION,
            'sha256': EAR_REFERENCE_SHA256}


def prepare(company, source_reference, source_version, content):
    require_access()
    if not is_manager() or not frappe.has_permission("Rehab Acupoint", "create"):
        frappe.throw("只有具有字典创建权限的康复管理者可以导入。", frappe.PermissionError)
    require_company(company)
    if not isinstance(source_reference, str) or not source_reference.strip() or len(source_reference.strip()) > 1000:
        frappe.throw("请填写不超过 1000 字的来源和使用授权依据。")
    if not isinstance(source_version, str) or not source_version.strip() or len(source_version.strip()) > 140:
        frappe.throw("请填写不超过 140 字的来源版本。")
    source_reference, source_version = source_reference.strip(), source_version.strip()
    try:
        rows = parse_csv(content)
    except ValueError as error:
        frappe.throw(str(error))
    return source_reference, source_version, rows


def validate_existing(company, rows):
    batch_meridians = {row["standard_code"] for row in rows if row["entry_kind"] == "Meridian"}
    existing_parents = {}
    for row in rows:
        key = digest([company, row["entry_kind"], row["standard_code"]])
        if frappe.db.exists("Rehab Acupoint", {"entry_key": key}):
            frappe.throw("同机构已有本批次编码，未导入任何词条；请核对后重试。")
        code = row["meridian_code"]
        if code and code not in batch_meridians and code not in existing_parents:
            name = frappe.db.get_value("Rehab Acupoint", {"entry_key": digest([company, "Meridian", code])}, "name")
            if not name:
                frappe.throw("所属经络编码不存在于本批次或同机构字典中。")
            parent = frappe.get_doc("Rehab Acupoint", name)
            parent.check_permission("read")
            if parent.company != company or parent.entry_kind != "Meridian" or parent.archived_at:
                frappe.throw("所属经络无效。")
            existing_parents[code] = name
    return existing_parents


@business_whitelist(methods=["POST"])
def preview(company, source_reference, source_version, content):
    source_reference, source_version, rows = prepare(company, source_reference, source_version, content)
    validate_existing(company, rows)
    return {"count": len(rows), "counts": {kind: sum(r["entry_kind"] == kind for r in rows) for kind in ("Meridian", "Body", "Ear")},
            "digest": batch_digest(company, source_reference, source_version, rows)}


@business_whitelist(methods=["POST"])
@controlled_write
def commit(company, source_reference, source_version, content, expected_digest):
    source_reference, source_version, rows = prepare(company, source_reference, source_version, content)
    if not isinstance(expected_digest, str) or expected_digest != batch_digest(company, source_reference, source_version, rows):
        frappe.throw("导入内容或来源已变化，请重新预检。")
    # Serialize all batches for the company, then re-check conflicts. The unique
    # entry key also protects against concurrent ordinary form creation.
    frappe.db.sql("select name from `tabCompany` where name=%s for update", (company,))
    parents = validate_existing(company, rows)
    point = "rehab_acupoint_" + uuid.uuid4().hex[:16]
    frappe.db.savepoint(point)
    try:
        for row in sorted(rows, key=lambda item: item["entry_kind"] != "Meridian"):
            doc = frappe.get_doc({"doctype": "Rehab Acupoint", "company": company,
                "entry_kind": row["entry_kind"], "standard_code": row["standard_code"],
                "entry_name": row["entry_name"], "meridian": parents.get(row["meridian_code"]),
                "aliases": row["aliases"], "pinyin": row["pinyin"],
                "source_reference": source_reference, "source_version": source_version, "enabled": 0})
            doc.insert()
            if row["entry_kind"] == "Meridian":
                parents[row["standard_code"]] = doc.name
    except Exception:
        frappe.db.rollback(save_point=point)
        raise
    return {"count": len(rows), "digest": expected_digest, "status": "待临床审核"}
