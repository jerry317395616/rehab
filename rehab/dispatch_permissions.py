"""Native grants and source scope for operational treatment responsibility."""
import frappe
from frappe.utils import getdate

ITEM = "Rehab Team Dispatch Item"
RULE = "Rehab Assignment Rule"
ORDER = "Rehab Order"


def native(right, doctype=ITEM, user=None):
    user = user or frappe.session.user
    if user == "Guest":
        return False
    account = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
    if not account or not account.enabled or account.user_type != "System User":
        return False
    if user == "Administrator":
        return True
    roles = set(frappe.get_roles(user))
    roles -= set(frappe.get_all("Role", filters={"name": ["in", list(roles)], "disabled": 1}, pluck="name"))
    return any(r.role in roles and not r.permlevel and not r.if_owner and r.get(right) for r in frappe.get_meta(doctype).permissions)


def lead_sql(team, user):
    actor, today = frappe.db.escape(user), frappe.db.escape(str(getdate()))
    return f"({team}.team_lead={actor} and exists(select 1 from `tabRehab Therapy Team Member` dm where dm.parent={team}.name and dm.parenttype='Rehab Therapy Team' and dm.therapist={actor} and dm.valid_from<={today} and (dm.valid_to is null or dm.valid_to>={today})))"


def order_scope(table, user):
    """Additional native-granted access; never substitutes for parent DocPerm."""
    roles = set(frappe.get_roles(user))
    reception = "登记与预约员" in roles and native("create", "Rehab Treatment Task", user)
    if not native("read", ORDER, user):
        return "1=0"
    dispatch = native("read", user=user) and native("read", RULE, user)
    if not (reception or dispatch):
        return "1=0"
    from rehab.assessment_api import _query_for
    try:
        scope = [f"{table}.{field} in ({_query_for(dt, user)})" for field, dt in (
            ("patient", "Patient"), ("company", "Company"), ("clinical_department", "Medical Department"), ("therapy_type", "Therapy Type"))]
        if reception:
            return " and ".join(scope)
        teams = _query_for("Rehab Therapy Team", user)
    except frappe.PermissionError:
        return "1=0"
    if not native("create", user=user):
        actor = frappe.db.escape(user)
        scope.append(f"(exists(select 1 from `tab{ITEM}` dd join `tabRehab Therapy Team` dt on dt.name=dd.origin_team where dd.rehab_order={table}.name and dd.origin_team in ({teams}) and dd.status in ('Pending','Returned') and (dd.returned_to={actor} or {lead_sql('dt',user)})) or exists(select 1 from `tab{RULE}` dr left join `tabRehab Therapy Team` dt on dt.name=dr.therapy_team where dr.rehab_order={table}.name and dr.action='Set' and dr.revision=(select max(dx.revision) from `tab{RULE}` dx where dx.rehab_order={table}.name) and (dr.assigned_to={actor} or (dt.name in ({teams}) and {lead_sql('dt',user)}))))")
    return " and ".join(scope)


def allows_order(doc, user=None):
    user = user or frappe.session.user
    return bool(frappe.db.sql(f"select name from `tab{ORDER}` where name=%s and ({order_scope('`tabRehab Order`',user)}) limit 1", doc.name))


def query(user=None):
    user = user or frappe.session.user
    from rehab.assessment_api import _query_for
    try:
        return f"`tab{ITEM}`.rehab_order in ({_query_for(ORDER,user)}) and `tab{ITEM}`.origin_team in ({_query_for('Rehab Therapy Team',user)})"
    except frappe.PermissionError:
        return "1=0"


def permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    if (ptype or permission_type or "read") not in ("read", "select", "create", "write"):
        return False
    user = user or frappe.session.user
    from rehab.assessment_api import _visible_link
    return all(_visible_link(dt, doc.get(field), user) for dt, field in ((ORDER,"rehab_order"),("Rehab Therapy Team","origin_team"),("Patient","patient"),("Company","company"),("Medical Department","department")))
