"""Workflow policy. Pure functions are also used by the deployment tests."""
import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar

STATES = ("Draft", "Pending Review", "Awaiting Signature", "Authorized", "Rejected", "Cancelled")
CONTENT_FIELDS_V1 = (
    "patient", "company", "care_setting", "clinical_department", "therapy_type",
    "sessions_planned", "start_date", "end_date", "frequency", "clinical_notes",
    "clinical_reviewer", "assigned_therapist", "requested_by",
)
CONTENT_FIELDS_V2 = CONTENT_FIELDS_V1 + ("order_term", "inpatient_record")
CONTENT_FIELDS_V3 = CONTENT_FIELDS_V2 + ('prescription_json',)
CONTENT_FIELDS = CONTENT_FIELDS_V3 + ('patient_encounter',)
PREVIOUS_CONTENT_SCHEMA = 'rehab-order-v2'
STRUCTURED_CONTENT_SCHEMA = 'rehab-order-v3'
CURRENT_CONTENT_SCHEMA = "rehab-order-v4"
LEGACY_CONTENT_SCHEMA = "rehab-order-v1"
STRUCTURED_CONTENT_SCHEMAS=(STRUCTURED_CONTENT_SCHEMA,CURRENT_CONTENT_SCHEMA)
CONTENT_SCHEMAS=(LEGACY_CONTENT_SCHEMA,PREVIOUS_CONTENT_SCHEMA,*STRUCTURED_CONTENT_SCHEMAS)
PROTECTED_FIELDS = (
    "status", "requested_by", "submitted_at", "reviewed_by", "reviewed_at",
    "review_comment", "order_digest", "signature_provider", "signature_reference",
    "signed_by", "signed_at", "signature_verified", "content_schema",
)
_trusted_transition = ContextVar("rehab_trusted_transition", default=False)


@contextmanager
def trusted_transition():
    token = _trusted_transition.set(True)
    try:
        yield
    finally:
        _trusted_transition.reset(token)


def is_trusted_transition():
    return _trusted_transition.get()


def content_digest(order):
    schema = order.get("content_schema") or LEGACY_CONTENT_SCHEMA
    if schema not in CONTENT_SCHEMAS:
        raise ValueError("医嘱签署内容版本无效。")
    fields = {LEGACY_CONTENT_SCHEMA:CONTENT_FIELDS_V1,PREVIOUS_CONTENT_SCHEMA:CONTENT_FIELDS_V2,STRUCTURED_CONTENT_SCHEMA:CONTENT_FIELDS_V3,CURRENT_CONTENT_SCHEMA:CONTENT_FIELDS}[schema]
    data = {key: str(order.get(key) or "") for key in fields}
    data["order_name"] = str(order.get("name") or "")
    data["schema_version"] = schema
    return hashlib.sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def content_error(order):
    schema = order.get("content_schema") or LEGACY_CONTENT_SCHEMA
    if schema not in CONTENT_SCHEMAS:
        return "医嘱签署内容版本无效，不能执行治疗或计费。"
    if schema == LEGACY_CONTENT_SCHEMA and (order.get("order_term") or order.get("inpatient_record")):
        return "历史签署版本不包含医嘱期限或住院关联，不能补写后继续使用。"
    if schema not in STRUCTURED_CONTENT_SCHEMAS and order.get('prescription_json'):
        return '历史签署版本不包含结构化治疗规则，不能补写后继续使用。'
    if schema != CURRENT_CONTENT_SCHEMA and order.get('patient_encounter'):
        return '历史签署版本不包含门诊关联，不能补写后继续使用。'
    if order.get('patient_encounter') and (order.get('care_setting') != 'Outpatient' or order.get('inpatient_record')):
        return '门诊关联与医嘱的就诊场景不一致。'
    if schema in (PREVIOUS_CONTENT_SCHEMA,*STRUCTURED_CONTENT_SCHEMAS) and order.get("order_term") not in (None,"","Long Term","Temporary"):
        return "医嘱期限分类无效，不能执行治疗或计费。"
    if schema in STRUCTURED_CONTENT_SCHEMAS:
        from rehab.prescription_rules import canonical,normalize,safety_error
        try:
            value=normalize(order.get('prescription_json'))
            if canonical(value)!=order.get('prescription_json'):return '结构化医嘱的冻结内容不是有效规范版本。'
            error=safety_error(value)
            if error:return error
        except ValueError as error:return str(error)
    return None


def authorization_error(order):
    error = content_error(order)
    if error:
        return error
    if order.get("status") != "Authorized":
        return "康复医嘱尚未完成临床确认及有效签章，不能执行治疗或计费。"
    if not order.get("reviewed_by") or order.get("reviewed_by") != order.get("clinical_reviewer"):
        return "康复医嘱缺少指定临床医生的确认记录。"
    if not order.get("reviewed_at") or not order.get("submitted_at"):
        return "康复医嘱缺少完整的提交与确认时间。"
    if not order.get("signature_verified"):
        return "康复医嘱的 CA 签章尚未通过验证。"
    if any(not order.get(k) for k in ("signature_provider", "signature_reference", "signed_at")):
        return "康复医嘱缺少可核验的签章证据。"
    if order.get("signed_by") != order.get("clinical_reviewer"):
        return "康复医嘱签署人与指定临床医生不一致。"
    if order.get("order_digest") != content_digest(order):
        return "康复医嘱内容与签署版本不一致。"
    return None

