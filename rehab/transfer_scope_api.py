"""Explicit episode/project range, without enrolment or cross-visit inference."""
import frappe
from rehab.transfer_rules import ORDER_FIELDS,frozen,source_orders

LINK_FIELDS=('name','modified','source_name','source_digest','episode','status','active_key')

def members(task,episode,start,end=None,current=True):
    from rehab.patient_episode_rules import LINK
    sql=('select t.name,t.rehab_order from `tabRehab Treatment Task` t '
        'where t.patient=%s and t.company=%s and t.therapy_type=%s and t.assigned_to=%s '
        "and t.status in ('Scheduled','Accepted') and t.starts_at>=%s "
        f"and exists (select 1 from `tab{LINK}` l where l.episode=%s and l.section='orders' "
        "and l.source_name=t.rehab_order and l.status='Active')")
    args=[task.patient,task.company,task.therapy_type,task.assigned_to,start,episode]
    if end:sql+=' and t.ends_at<=%s';args.append(end)
    return frappe.db.sql(sql+' order by t.name limit 101'+(' lock in share mode' if current else ''),tuple(args),as_dict=True)

def lock_orders(task,episode,kind,start,end=None):
    from rehab import scheduling_api as S
    names={task.rehab_order}
    if kind=='episode-project':names.update(row.rehab_order for row in members(task,episode,start,end,False))
    if len(names)>100:frappe.throw('转派医嘱范围过大，请缩小日期范围。')
    # Same sorted order for every cross-order request; patient/staff/task locks follow.
    return {name:S._order(name,lock=True) for name in sorted(names)}

def links(parent,orders,encounter,lock=False):
    from rehab import patient_episode_api as E
    from rehab.treatment_hold_rules import order_encounter
    result=[]
    for order in orders.values():
        if (order.patient,order.company,order_encounter(order))!=(parent.patient,parent.company,encounter):
            frappe.throw('转派范围中的医嘱不属于同一患者、就诊和康复疗程。',frappe.PermissionError)
        rows=frappe.db.sql(f"select name from `tab{E.LINK}` where episode=%s and section='orders' and source_name=%s and status='Active' limit 2"+(' for update' if lock else ' lock in share mode'),(parent.name,order.name),as_dict=True)
        if len(rows)!=1:frappe.throw('范围内医嘱缺少唯一有效的疗程关联，请重新核对。')
        link,_,current=E.read_link(rows[0].name,parent,lock=lock)
        if not current:frappe.throw('范围内疗程医嘱关联已变化，请重新预览。')
        result.append(frozen(link,LINK_FIELDS))
    return result

def current_orders(value,lock=False):
    orders={}
    for source in sorted(source_orders(value),key=lambda row:row['name']):
        rows=frappe.db.sql('select * from `tabRehab Order` where name=%s'+(' for update' if lock else ' lock in share mode'),(source['name'],),as_dict=True)
        if len(rows)!=1:return None
        orders[source['name']]=frappe.get_doc(dict(doctype='Rehab Order',**rows[0]))
    return orders

def matches_orders(value,orders):
    return orders is not None and {n:frozen(o,ORDER_FIELDS) for n,o in orders.items()}=={o['name']:o for o in source_orders(value)}

def links_unchanged(value):
    from rehab.patient_episode_rules import LINK
    for original in value.get('episode_links',[]):
        rows=frappe.db.sql(f'select * from `tab{LINK}` where name=%s lock in share mode',(original['name'],),as_dict=True)
        if len(rows)!=1 or frozen(rows[0],LINK_FIELDS)!=original:return False
    return True
