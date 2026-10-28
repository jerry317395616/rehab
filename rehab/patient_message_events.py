"""After-commit, recipient-only hints with no patient or message contents."""
import frappe
from frappe.realtime import get_user_room


def schedule_hint(name, recipient):
    def after_commit():
        try:
            row=frappe.db.get_value('Rehab Patient Message',name,['direction','recipient','access'],as_dict=True)
            if not row or row.direction!='Patient' or row.recipient!=recipient:return
            if frappe.db.get_value('Rehab Patient Access',row.access,'status')!='Active':return
            account=frappe.db.get_value('User',recipient,['enabled','user_type'],as_dict=True)
            if account and account.enabled and account.user_type=='System User':
                frappe.publish_realtime('rehab_patient_message_changed',{},room=get_user_room(recipient))
        except Exception:
            # A hint must not undo the committed message; the inbox also polls.
            return
    frappe.db.after_commit.add(after_commit)
