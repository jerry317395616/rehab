from frappe.model.document import Document
from rehab.scheduling_masters import prevent_delete, validate_master


class RehabStaffShift(Document):
    def validate(self):
        validate_master(self)

    def on_trash(self):
        prevent_delete()

    def before_rename(self, *args, **kwargs):
        prevent_delete()

    def rename(self, *args, **kwargs):
        prevent_delete()

    def before_discard(self):
        prevent_delete()
