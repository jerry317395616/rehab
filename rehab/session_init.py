"""Finish native CSRF initialization before a new login can open parallel tabs."""
import frappe


def mark_new_session(login_manager=None):
    # Session creation precedes HTTPRequest's CSRF validation on password login.
    # Defer generation until native validation of that login request is complete.
    frappe.flags.rehab_session_needs_csrf = True


def initialize_csrf(response=None, request=None):
    # Use Frappe's own generator and persistence. Generating on the first page
    # lets parallel GET requests race on tabSessions and return different tokens.
    if frappe.flags.rehab_session_needs_csrf and frappe.session.user != 'Guest':
        from frappe.sessions import get_csrf_token
        get_csrf_token()
        frappe.flags.rehab_session_needs_csrf = False
