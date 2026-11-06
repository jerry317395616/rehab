from frappe.model.document import Document

from rehab.project_equipment import protect_category


class RehabEquipmentType(Document):
    def on_trash(self):
        protect_category(self)

    def before_rename(self, old, new, merge=False):
        protect_category(self)
