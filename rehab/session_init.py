"""Finish native CSRF initialization before a new login can open parallel tabs."""
import frappe


def initialize_csrf(login_manager=None):
    # Use Frappe's own generator and persistence. Generating on the first page
    # lets parallel GET requests race on tabSessions and return different tokens.
    if frappe.session.user != 'Guest':
        from frappe.sessions import get_csrf_token
        get_csrf_token()
