"""Refresh hints only after a committed task change, with no clinical payload."""
import frappe
from frappe.realtime import get_user_room

from rehab.task_reminder_rules import FIELDS, fingerprint, recipients


def changed(doc, method=None):
    if doc.doctype not in FIELDS or not doc.name:
        return
    before = fingerprint(doc.doctype, doc.get_doc_before_save())
    after = fingerprint(doc.doctype, doc)
    if before == after:
        return
    doctype, name = doc.doctype, doc.name
    pending = getattr(frappe.local, '_rehab_task_reminders', None)
    if pending is None:
        pending = frappe.local._rehab_task_reminders = {}
    key = (doctype, name)
    if key in pending:
        return  # The first snapshot and final committed row determine recipients.
    pending[key] = before

    def send_if_committed():
        # Savepoint rollbacks do not necessarily remove post-commit callbacks.
        # Compare the original snapshot with the final committed row so a
        # rolled-back or reverted batch emits no hint, even after several saves.
        try:
            final = frappe.db.get_value(doctype, name, list(FIELDS[doctype]), as_dict=True)
            final = fingerprint(doctype, final)
            for user in recipients(pending.get(key), final):
                account = frappe.db.get_value('User', user, ['enabled', 'user_type'], as_dict=True)
                if account and account.enabled and account.user_type == 'System User':
                    # Explicit room prevents Frappe's background-job task_id from
                    # overriding a user-targeted event with a job-progress room.
                    frappe.publish_realtime('rehab_tasks_changed', {}, room=get_user_room(user))
        except Exception:
            # A transient realtime failure must never undo a committed care action.
            # The inbox also refreshes from current source rows on a timer.
            return
        finally:
            pending.pop(key, None)

    frappe.db.after_commit.add(send_if_committed)
    frappe.db.after_rollback.add(lambda: pending.pop(key, None))
