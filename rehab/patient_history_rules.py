"""Approved MPI scope; original patient/visit/episode identities stay intact."""
from datetime import datetime
from rehab.patient_portal_rules import digest
from rehab.patient_mpi_rules import chain_root

SCHEMA='rehab-patient-history-scope-v1'
MAX=500


def scope(patient,nodes,approvals,as_of):
    def fail():raise ValueError('患者身份关联或独立审核依据不完整，请先核对；不能按单一旧编号的零历史放行。')
    def instant(value):
        try:r=datetime.fromisoformat(str(value))
        except (TypeError,ValueError):fail()
        if r.tzinfo:fail()
        return r
    clock=instant(as_of)
    if not isinstance(patient,str) or not patient or len(nodes)>MAX or len(approvals)>MAX:fail()
    by={r['name']:r for r in nodes};proof={r['name']:r for r in approvals}
    if len(by)!=len(nodes) or len(proof)!=len(approvals):fail()
    if not nodes:
        if approvals:fail()
        primary=patient;root=None;members=[patient]
    else:
        members=[r.get('patient') for r in nodes]
        if any(not isinstance(p,str) or not p for p in members) or len(set(members))!=len(members) or patient not in members:fail()
        parents={r['name']:r.get('merged_into') or None for r in nodes}
        leaf=next(r for r in nodes if r['patient']==patient);root=chain_root(leaf['name'],parents,MAX)
        used=set()
        for r in nodes:
            if chain_root(r['name'],parents,MAX)!=root:fail()
            if r['name']==root:
                if r.get('status')!='Active' or r.get('merged_into') or r.get('merge_request') or r.get('merged_at'):fail()
            else:
                a=proof.get(r.get('merge_request'));parent=by.get(r.get('merged_into'))
                if not a or not parent or r.get('status')!='Merged' or not r.get('merged_at'):fail()
                if (a.get('action_type'),a.get('status'),a.get('source_identity'),a.get('target_identity'),a.get('source_patient'),a.get('target_patient'))!=('Merge','Approved',r['name'],parent['name'],r['patient'],parent['patient']):fail()
                if not a.get('requested_by') or not a.get('reviewed_by') or a['requested_by']==a['reviewed_by']:fail()
                if not instant(a.get('requested_at'))<=instant(a.get('reviewed_at'))<=clock or instant(r['merged_at'])>clock:fail()
                used.add(a['name'])
        if used!=set(proof):fail()
        primary=by[root]['patient']
    return dict(schema=SCHEMA,patient=patient,identity=root,primary_patient=primary,patients=sorted(members),
        source_digest=digest(dict(identities=sorted(nodes,key=lambda r:r['name']),approvals=sorted(approvals,key=lambda r:r['name']))))


def assemble_history(context,records,single):
    """Aggregate independently reconciled original-patient histories.

    Cross-patient references remain errors even inside one approved MPI group;
    approval to group identities is not approval to rewrite a clinical source.
    """
    from rehab.insurance_history_rules import index
    members=context.get('patient_members',[context['patient']])
    if not isinstance(members,list) or not members or len(members)>MAX or len(set(members))!=len(members) or context['patient'] not in members:raise ValueError('历史采集的患者身份范围无效。')
    if len(members)==1:
        result=single(context,records);result['patient_members']=members;return result
    customers=context.get('patient_customers',{})
    if set(customers)!=set(members):raise ValueError('历史采集缺少每个原患者的原生客户归属。')
    # Validate the whole bounded source set before partitioning it.
    for values in records.values():
        if isinstance(values,list):index(values)
    headers={r['name']:r.get('patient') for r in records['invoices']};parts=[]
    scoped={'orders','tasks','sessions','invoices','admissions','clinical_records','nursing_tasks','executions'}
    for patient in members:
        subset={}
        for group,values in records.items():
            if group in scoped:
                subset[group]=[r for r in values if r.get('patient')==patient or patient==context['patient'] and r.get('patient') not in members]
            elif group=='items':subset[group]=[r for r in values if headers.get(r.get('parent'))==patient or patient==context['patient'] and headers.get(r.get('parent')) not in members]
            else:subset[group]=values
        local=dict(context,patient=patient,customer=customers[patient]);local.pop('patient_members',None);local.pop('patient_customers',None)
        h=single(local,subset)
        for section in ('services','plans','charges','clinical_documents','execution_records','financial_totals'):
            for row in h.get(section) or []:row['patient']=patient
        parts.append(h)
    result={k:v for k,v in parts[0].items() if k not in ('services','plans','charges','clinical_documents','execution_records','financial_totals','issues','counts')}
    result.update(patient=context['patient'],patient_members=members,source_complete=all(h['source_complete'] for h in parts),
        scope='本系统同机构、当前已独立审核主索引关联下各原患者的历史；保留原患者、就诊、疗程和收费归属，不包含未接入的HIS历史。')
    for section in ('services','plans','charges','clinical_documents','execution_records','issues'):
        if any(section in h for h in parts):result[section]=[row for h in parts for row in h.get(section,[])]
    result['financial_totals']=[row for h in parts for row in h['financial_totals']] if result['source_complete'] else None
    keys={k for h in parts for k in h['counts']};result['counts']={k:sum(h['counts'].get(k,0) for h in parts) for k in keys}
    return result
