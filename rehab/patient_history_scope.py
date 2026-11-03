"""Internal current MPI traversal, without creating identities or widening ACLs."""
import frappe
from frappe.utils import now_datetime
from rehab.patient_history_rules import scope,MAX
from rehab.protocol_api import checked

IDENTITY='Rehab MPI Identity'
NODE='name,patient,status,merged_into,merged_at,merge_request,modified'
APPROVAL='name,action_type,status,source_identity,target_identity,source_patient,target_patient,requested_by,requested_at,reviewed_by,reviewed_at,modified'


def capture(patient):
    suffix=' lock in share mode nowait'
    def read(where,args):
        rows=frappe.db.sql('select '+NODE+' from `tab'+IDENTITY+'` where '+where+' order by name limit '+str(MAX+1)+suffix,args,as_dict=True)
        if len(rows)>MAX:frappe.throw('患者身份关联过多，不能截取后按完整历史处理。')
        return rows
    initial=read('patient=%s',(patient,))
    if not initial:return checked(scope,patient,[],[],now_datetime())
    if len(initial)!=1:frappe.throw('患者主索引不唯一，请先核对身份。')
    by={initial[0].name:initial[0]};node=initial[0];seen=set()
    while node.merged_into:
        if node.name in seen or len(seen)>=MAX:frappe.throw('患者主索引关联存在循环或过多。')
        seen.add(node.name);found=read('name=%s',(node.merged_into,))
        if len(found)!=1:frappe.throw('患者主索引的原关联目标缺失。')
        node=found[0];by[node.name]=node
    front=[node.name];expanded=set()
    while front:
        if any(n in expanded for n in front):frappe.throw('患者主索引关联存在循环。')
        expanded.update(front);children=read('merged_into in %s',(tuple(sorted(front)),))
        by.update({r.name:r for r in children})
        if len(by)>MAX:frappe.throw('患者身份关联过多，不能截断历史。')
        front=[r.name for r in children]
    nodes=list(by.values());names={r.merge_request for r in nodes if r.merge_request}
    approvals=frappe.db.sql('select '+APPROVAL+' from `tabRehab MPI Merge Request` where name in %s order by name'+suffix,(tuple(sorted(names)),),as_dict=True) if names else []
    plain=lambda rows:[{k:str(v) if v is not None else None for k,v in r.items()} for r in rows]
    return checked(scope,patient,plain(nodes),plain(approvals),now_datetime())


def cohorts(patients):
    return {p:capture(p) for p in sorted(set(patients)) if p}


def expanded(patients):
    return sorted({member for value in cohorts(patients).values() for member in value['patients']})


def lock_patients(value):
    members=value['patients']
    rows=frappe.db.sql('select name from tabPatient where name in %s order by name for update nowait',(tuple(members),))
    if len(rows)!=len(members):frappe.throw('患者身份关联的原档案缺失，请先核对。')
