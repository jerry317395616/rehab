from frappe.model.document import Document

from rehab import charge_access as A
from rehab.therapy_properties import sync_category


class RehabTherapyCategory(Document):
    def validate(self):
        self.category_name = A.text(self.category_name, 60)
        self.sort_order = A.integer(self.sort_order or 0, 0, 100000)
        self.disabled = A.switch(int(self.disabled or 0))

    def on_update(self):
        sync_category(self)
