"""Institutional review triggers for new treatment and assessment orders."""

import frappe


ORDER_KINDS = {"Treatment": "康复医嘱", "Assessment": "评估医嘱"}


def review_requirement(company, item, *, issuer=None, lock=False):
    """Resolve against the issuer and clinical item already verified by the caller."""
    if not company or item.get("kind") not in ORDER_KINDS:
        frappe.throw("无法确定开立机构或医嘱类型，请重新选择本次就诊及医嘱项目。")

    # Rule writers exclusively lock the company, including when inserting its
    # first rule. Concurrent issuers share the lock until the order is saved.
    if lock:
        frappe.db.sql("select name from `tabCompany` where name=%s lock in share mode", (company,))

    values = {
        "company": company,
        "kind": ORDER_KINDS[item["kind"]],
        "user": issuer or frappe.session.user,
        "therapy": item.get("therapy_type") or "",
        "order_item": item.get("order_item") or "",
        "template": item.get("template") or "",
    }
    query = """
        select r.rule_name
        from `tabRehab Order Review Rule` r
        left join `tabHas Role` h on h.parenttype='User' and h.parentfield='roles'
            and h.parent=%(user)s and h.role=r.issuer_role
        left join `tabRole` active_role on active_role.name=h.role and active_role.disabled=0
        where r.company=%(company)s and r.enabled=1 and r.order_kind in ('全部', %(kind)s)
            and (coalesce(r.issuing_user,'')='' or r.issuing_user=%(user)s)
            and (coalesce(r.issuer_role,'')='' or active_role.name is not null)
            and (coalesce(r.therapy_type,'')='' or r.therapy_type=%(therapy)s)
            and (coalesce(r.order_item,'')='' or r.order_item=%(order_item)s)
            and (coalesce(r.assessment_template,'')='' or r.assessment_template=%(template)s)
        order by r.name limit 1
    """
    rows = frappe.db.sql(query + (" lock in share mode" if lock else ""), values)
    return {"required": bool(rows), "reason": f"符合院内医嘱复核规则「{rows[0][0]}」。" if rows else ""}
