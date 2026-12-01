"""Keep empty native page ACLs closed for previously restricted Rehab pages."""
import frappe
from frappe.core.doctype.custom_role.custom_role import get_custom_allowed_roles


class RestrictedRehabPage:
    def is_permitted(self):
        if self.module == "Rehab" and self.name in {"rehab-checkin-stations", "rehab-insurance-audit"}:
            if frappe.session.user == "Administrator":
                return True
            if not self.get("roles") and not get_custom_allowed_roles("page", self.name):
                return False
        return super().is_permitted()
