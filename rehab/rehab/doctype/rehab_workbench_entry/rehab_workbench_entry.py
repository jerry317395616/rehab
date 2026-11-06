from frappe.model.document import Document

from rehab.workbench_v15_store import guard


class RehabWorkbenchEntry(Document):
    before_insert = guard
    validate = guard
    on_trash = guard
    before_rename = guard
