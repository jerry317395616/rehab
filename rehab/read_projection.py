"""Short-lived linked source reads for known, repeatable-read projections.

SQL membership is rebuilt and native document permission runs on every lookup.
Only duplicate database reads are reused; there is no shared authorization cache.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

_scope = ContextVar('rehab_read_projection', default=None)
MAX_ENTRIES = 4096


def _native_policy(doctype):
    import frappe
    if doctype not in ('Patient', 'Company'):
        return False
    from frappe.model.base_document import get_controller
    from frappe.model.document import Document
    meta = frappe.get_meta(doctype)
    if meta.issingle or meta.is_virtual:
        return False
    controller = get_controller(doctype)
    if controller.__init__ is not Document.__init__ or controller.load_from_db is not Document.load_from_db:
        return False
    for hook, allowed in (
            ('has_permission', {'rehab.display_scope.native_permission',
                'erpnext.stock.doctype.company_restriction.company_restriction.has_inherited_permission'}),
            ('permission_query_conditions', {'rehab.display_scope.native_query',
                'erpnext.stock.doctype.company_restriction.company_restriction.get_inherited_permission_query_conditions'})):
        hooks = frappe.get_hooks(hook) or {}
        for target in (doctype, '*'):
            values = hooks.get(target) or []
            if isinstance(values, str):
                values = [values]
            if not set(values).issubset(allowed):
                return False
    return True


class _Reads:
    def __init__(self):
        self.values = {}
        self.connection = None
        self.physical = None
        self.writes = None
        self.rebind = True
        self.reprobe = True
        self.supported = False
        self.hits = 0
        self.reads = 0

    def invalidate(self):
        self.values.clear()
        self.rebind = self.reprobe = True

    def sync(self):
        import frappe
        db = getattr(frappe.local, 'db', None)
        writes = getattr(db, 'transaction_writes', None)
        physical = getattr(db, '_conn', None)
        if db is None or writes is None or physical is None:
            return False
        if self.connection is not db or self.physical is not physical:
            self.invalidate()
            self.connection = db
            self.physical = physical
        if self.writes != writes:
            self.values.clear()
            self.writes = writes
        if self.rebind:
            managers = [getattr(db, name, None) for name in ('after_commit', 'after_rollback')]
            if not all(callable(getattr(manager, 'add', None)) for manager in managers):
                return False
            for manager in managers:
                manager.add(self.invalidate)
            self.rebind = False
        if self.reprobe:
            self.supported = False
            if db.db_type == 'mariadb':
                try:
                    rows = db.sql('select @@tx_isolation')
                    self.supported = bool(rows and rows[0][0] == 'REPEATABLE-READ')
                except Exception:
                    # Unsupported engines/settings use the ordinary reader.
                    self.supported = False
            self.reprobe = False
        return self.supported

    def close(self):
        self.values.clear()
        self.connection = None
        self.physical = None


@contextmanager
def projection():
    current = _scope.get()
    if current is not None:
        yield current
        return
    state = _Reads()
    token = _scope.set(state)
    try:
        yield state
    finally:
        state.close()
        _scope.reset(token)


def read_view(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with projection():
            return fn(*args, **kwargs)
    return wrapped


def linked(doctype, name, user, ordinary):
    state = _scope.get()
    if state is None:
        return ordinary()
    import frappe
    from rehab.insurance_current import using_current
    if using_current() or not _native_policy(doctype) or not state.sync():
        return ordinary()
    try:
        # Rebuild the native query every time. Role, sharing and User Permission
        # changes cannot borrow a result from a different SQL predicate or actor.
        query = frappe.get_list(doctype, filters={'name': name}, fields=['name'],
                                user=user, limit_page_length=1, run=False)
        key = (user, doctype, name, query.get_sql())
        item = state.values.get(key)
        if item is None:
            rows = query.run(as_dict=True)
            item = (bool(rows), frappe.get_doc(doctype, name) if rows else None)
            state.reads += 1
            if len(state.values) < MAX_ENTRIES:
                state.values[key] = item
        else:
            state.hits += 1
    except frappe.PermissionError:
        return False
    # Authorization is never memoized: run the actual native permission check
    # on each reference, including repeated references and every source row.
    return bool(item[0] and frappe.has_permission(doctype, 'read', doc=item[1], user=user))
