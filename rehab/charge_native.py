"""Keep managed service financial masters authoritative across native entry points."""

import frappe


def managed(item_code):
    return bool(item_code and frappe.db.get_value("Item", item_code, "rehab_charge_managed"))


class TherapyChargeMixin:
    def enable_disable_item(self):
        if not managed(self.item):
            return super().enable_disable_item()

    def update_item_and_item_price(self):
        if not managed(self.item):
            return super().update_item_and_item_price()


def price_lock(doc, method=None):
    if managed(doc.item_code):
        frappe.db.get_value("Item", doc.item_code, "name", for_update=True)


def protect_item_code(doc, *args, **kwargs):
    if managed(doc.name):
        frappe.throw("收费目录编码用于关联及历史追溯，创建后不能改名或合并。")


class MultiChargeInvoiceMixin:
    def run_method(self, method, *args, **kwargs):
        if method not in ("on_submit", "on_cancel") or not any(
            row.get("rehab_charge_line") for row in self.items
        ):
            return super().run_method(method, *args, **kwargs)
        # Frappe composes these hooks per request. Replace only Healthcare's
        # reference marker callback and keep the original chain and ordering.
        hooks = frappe.get_doc_hooks()
        invoice_hooks = hooks.get("Sales Invoice", {})
        original = "healthcare.healthcare.utils.manage_invoice_submit_cancel"
        event = invoice_hooks.get(method, [])
        if original not in event:
            return super().run_method(method, *args, **kwargs)
        replacement = "rehab.charge_native.mark_invoice_sources"
        frappe.local.doc_events_hooks = hooks | {
            "Sales Invoice": invoice_hooks
            | {method: [replacement if name == original else name for name in event]}
        }
        try:
            return super().run_method(method, *args, **kwargs)
        finally:
            frappe.local.doc_events_hooks = hooks


def mark_invoice_sources(invoice, method):
    from healthcare.healthcare.utils import manage_invoice_submit_cancel

    seen = set()
    repeated = []
    for row in invoice.items:
        if row.reference_dt != "Therapy Session" or not row.rehab_charge_line:
            continue
        if row.reference_dn in seen:
            repeated.append((row, row.reference_dt, row.reference_dn))
            row.reference_dt = row.reference_dn = None
        else:
            seen.add(row.reference_dn)
    try:
        # Only the native marker sees a single occurrence. The persisted
        # invoice and its insurance rows retain their exact service references.
        manage_invoice_submit_cancel(invoice, method)
    finally:
        for row, doctype, name in repeated:
            row.reference_dt = doctype
            row.reference_dn = name
