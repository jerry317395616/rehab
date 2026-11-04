"""Read-only full-range transfer diagnostics, before any immutable request exists."""
import frappe
from rehab.transfer_diagnostic_rules import issue,classify,overlaps,ready

def attempt(fn,code=None):
    messages=list(frappe.local.message_log or [])
    try:
        fn();return None
    except (frappe.QueryDeadlockError,frappe.QueryTimeoutError):raise
    except frappe.PermissionError:return issue('ACCESS')
    except frappe.ValidationError as error:return issue(code) if code else classify(error)
    finally:frappe.local.message_log=messages

def pending_tasks(order,names):
    from rehab import transfer_api as api
    rows=frappe.db.sql(f'select r.name from `tab{api.REQUEST}` r left join `tab{api.DECISION}` d on d.transfer_request=r.name where r.patient=%s and r.company=%s and d.name is null order by r.name limit 2001 for update',(order.patient,order.company),as_dict=True)
    if len(rows)>2000:frappe.throw('该患者待接收交接过多，请先核对原申请。')
    result=set()
    for row in rows:
        snapshot=api.snapshot(frappe.get_doc(api.REQUEST,row.name));result.update(set(names)&{t['name'] for t in snapshot['tasks']})
    return result

def report(docs,orders,receiver,team):
    from rehab import transfer_api as api,scheduling_api as S
    from rehab.treatment_hold_api import assert_allowed
    values=[d.as_dict() for d in docs];related=overlaps(values);names=[d.name for d in docs]
    pending=pending_tasks(orders[docs[0].rehab_order],names);rows=[]
    for doc in docs:
        issues=[];order=orders[doc.rehab_order]
        if doc.status not in ('Scheduled','Accepted'):issues.append(issue('STATE'))
        if doc.get('native_appointment') or doc.get('therapy_session'):issues.append(issue('NATIVE_LINK'))
        if related[doc.name]:issues.append(dict(**issue('OVERLAP'),related_tasks=related[doc.name]))
        if doc.name in pending:issues.append(issue('PENDING'))
        if not api.receiver_ok(doc,receiver):issues.append(issue('RECEIVER'))
        for problem in (attempt(lambda:S._order(order.name,planning=True),'ORDER_STATE'),attempt(lambda:api._unstarted(doc),'RECORDED'),attempt(lambda:assert_allowed(order,doc.assigned_to,doc.name),'HOLD')):
            if problem:issues.append(problem)
        if not any(i['code'] in ('STATE','NATIVE_LINK','RECORDED','RECEIVER') for i in issues):
            problem=attempt(lambda:S._slot(order,receiver,doc.starts_at,doc.ends_at,doc.room,doc.equipment,exclude=names,dose_exclude=doc.name,therapy_team=doc.get('therapy_team') if team is None else team or None))
            if problem:issues.append(problem)
        # Multiple validators may name the same public condition.
        issues=list({row['code']:row for row in issues}.values())
        rows.append(dict(name=doc.name,rehab_order=doc.rehab_order,starts_at=str(doc.starts_at),ends_at=str(doc.ends_at),status=doc.status,issues=issues,ready=not issues))
    return dict(rows=rows,ready=ready(rows),ready_count=sum(row['ready'] for row in rows),blocked_count=sum(not row['ready'] for row in rows),total=len(rows))
