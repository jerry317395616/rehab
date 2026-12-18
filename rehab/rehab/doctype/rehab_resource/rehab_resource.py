from frappe.model.document import Document
from rehab.scheduling_masters import prevent_delete, validate_master


class RehabResource(Document):
    def validate(self):
        validate_master(self)

    def after_insert(self):
        if self.resource_type == "Room":
            from rehab.room_policy import installed, ensure
            if installed():
                ensure(self.name)

    def on_trash(self):
        prevent_delete()

    def before_rename(self, *args, **kwargs):
        prevent_delete()

    def rename(self, *args, **kwargs):
        prevent_delete()

    def before_discard(self):
        prevent_delete()
