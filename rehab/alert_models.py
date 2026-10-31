"""Only application transitions can write these retained operational records."""
import json
import frappe
from frappe.model.document import Document
from rehab.alert_rules import operation, normalize, canonical, SOURCES, INSTITUTIONAL_KINDS
from rehab.assessment_rules import digest
from rehab.followup_models import same


class AlertDocument(Document):
    def before_insert(self):
        self._authorized()

    def before_validate(self):
        self._authorized()

    def _authorized(self):
        allowed = {'Rehab Alert Rule': ('create', 'enable', 'disable', 'scan'), 'Rehab Alert': ('detect', 'acknowledge', 'resolve', 'clear'), 'Rehab Alert Event': ('event',)}
        if self.docstatus or operation() not in allowed.get(self.doctype, ()):
            frappe.throw('预警配置和处理记录须通过预警中心操作。', frappe.PermissionError)

    def validate(self):
        self._authorized()
        old = self.get_doc_before_save()
        if self.doctype == 'Rehab Alert Rule':
            rules = normalize(self.rule_json)
            if self.rule_json != canonical(rules) or self.rule_digest != digest(rules) or self.kind != rules['kind']:
                frappe.throw('预警规则内容摘要不一致。')
            if self.version_key != digest([self.family, self.version]):
                frappe.throw('预警规则版本无效。')
            if old:
                fields = {'last_scan_at', 'scan_cursor', 'reconcile_cursor', 'last_scan_count', 'last_scan_error'} if operation() == 'scan' else {'status', 'changed_by', 'changed_at', 'change_reason'}
                same(self, old, fields)
                if operation() == 'enable' and old.status != 'Draft':
                    frappe.throw('只可启用草稿规则；修改已启用规则须建立新版本。')
            elif operation() != 'create' or self.status != 'Draft' or self.created_by != frappe.session.user:
                frappe.throw('建立规则操作无效。')
        elif self.doctype == 'Rehab Alert':
            if self.kind not in SOURCES or self.source_doctype != SOURCES[self.kind][0] or digest(json.loads(self.rule_snapshot)) != self.rule_digest:
                frappe.throw('预警来源或冻结规则不一致。')
            if bool(self.patient) != (self.kind not in INSTITUTIONAL_KINDS):
                frappe.throw('机构或科室质控审核预警不关联单个患者；其他预警必须保留原患者身份。')
            if not old and self.escalated_from:
                parent=frappe.get_doc('Rehab Alert',self.escalated_from,for_update=True)
                fields=('family','kind','company','patient','department','source_doctype','source_name')
                if parent.escalated_from or parent.status!='Open' or not parent.active_key or any(str(parent.get(k) or '')!=str(self.get(k) or '') for k in fields) or parent.recipient==self.recipient:
                    frappe.throw('升级预警须关联同一来源、仍待确认的原始预警。')
            if old:
                same(self, old, {'status', 'acknowledged_by', 'acknowledged_at', 'resolved_by', 'resolved_at', 'resolution_note', 'cleared_at', 'active_key'})
            elif operation() != 'detect' or self.status != 'Open':
                frappe.throw('预警建立状态无效。')
        elif old or self.actor != frappe.session.user:
            frappe.throw('预警处理历史只能追加。', frappe.PermissionError)

    def on_trash(self, *args, **kwargs):
        frappe.throw('预警及其处理历史须保留，不支持删除、改名或直接作废。', frappe.PermissionError)

    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash

    def rename(self, *args, **kwargs):
        self.on_trash()
