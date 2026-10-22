import frappe
from frappe.model.document import Document


class RehabSettings(Document):
    def validate(self):
        # Informational status, never a client-controlled bypass flag.
        self.ca_status = "Not Configured"
        self.his_status = "Not Configured"
        self.require_clinical_signature = 1

