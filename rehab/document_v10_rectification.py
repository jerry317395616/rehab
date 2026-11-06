"""Assigned corrective actions, independent review and separate closure."""
import hashlib
import frappe
from frappe.utils import now_datetime,get_datetime
from rehab import document_v10_store as S, document_v10_quality as Q
from rehab.protocol_api import version, checked
from rehab.knowledge_permissions import reviewer as professional
from rehab.document_v10_qc_rules import text,confirm,independent

ACTIONS={'issue_assign','issue_accept','issue_feedback_save','issue_feedback_submit','issue_review','issue_close','issue_reopen','issue_remind'}

def access(doc=None):
    S.access()
    if doc and frappe.session.user not in (doc.responsible,doc.reviewer) and not Q.reader():S.deny('仅问题责任人、指定复核人或授权质控员可访问。')

def caps(doc):
    access(doc);v=Q.value(doc);me=frappe.session.user
    return dict(can_assign=Q.writer() and doc.status not in ('Pending Review','Approved','Closed'),
        can_accept=doc.status=='Assigned' and doc.responsible==me,
        can_feedback=doc.status in ('Assigned','In Progress','Returned') and doc.responsible==me,
        can_submit=doc.status in ('In Progress','Returned') and doc.responsible==me,
        can_review=doc.status=='Pending Review' and doc.reviewer==me and me!=doc.responsible and professional(),
        can_close=doc.status=='Approved' and doc.reviewer==me and professional() and me!=doc.responsible,
        can_reopen=doc.status=='Closed' and Q.writer(),can_remind=doc.status!='Closed' and Q.writer(),
        overdue=doc.status!='Closed' and bool(v.get('due_at') and get_datetime(v['due_at'])<now_datetime()))

def queue(filters,page=1):
    access();result=S.records(['QCIssue'],filters,1,limit=2000)
    rows=[]
    for row in result['rows']:
        doc=S.read(row['name'])
        if frappe.session.user not in (doc.responsible,doc.reviewer) and not Q.reader():continue
        c=caps(doc)
        if filters.get('overdue') and not c['overdue']:continue
        row['capabilities']=c;row['overdue']=c['overdue'];rows.append(row)
    return dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=len(rows)>page*20)

def detail(name):
    doc=S.read(name,kind='QCIssue');access(doc);v=Q.value(doc)
    current=[]
    for ref in v.get('source_refs',[]):
        s,gap=Q.safe_source(ref);current.append(dict(source=s,gap=gap))
    return dict(record=S.public(doc),content=v,history=S.history(doc),current_source=current[0]['source'] if current else None,current_sources=current,capabilities=caps(doc))

def file_evidence(name,doc,expected=None):
    file=frappe.get_doc('File',S.V.ident(name));file.check_permission('read')
    if not file.is_private or not file.attached_to_doctype or not file.attached_to_name:S.deny('整改附件必须是已授权来源的私有文件。')
    original=Q.source(dict(doctype=file.attached_to_doctype,name=file.attached_to_name),doc.patient,doc.encounter_key)
    content=file.get_content();content=content.encode() if isinstance(content,str) else content
    actual=hashlib.sha256(content).hexdigest()
    if expected and (expected.get('digest')!=actual or expected.get('source_digest')!=original['digest'] or expected.get('source_modified') and expected['source_modified']!=original['modified']):frappe.throw('附件版本或所对应源版本已变化。')
    return dict(name=file.name,file_name=file.file_name,digest=actual,source_digest=original['digest'],source_modified=original['modified'],source_ref=Q.ref_of(original))

def evidence(doc,entries,attachments):
    if not entries:frappe.throw('请选择与本问题关联的实际源记录，并提交核对证据。')
    v=Q.value(doc);original={(r['doctype'],r['name']) for r in v['hit_snapshot'].get('source_refs',[])}
    if not any((r.get('doctype'),r.get('name')) in original for r in entries):frappe.throw('证据必须包含原问题所指向的具体业务记录。')
    refs=[]
    for ref in entries:
        item=Q.source(ref,doc.patient,doc.encounter_key)
        if ref.get('digest') and ref['digest']!=item['digest'] or ref.get('modified') and ref['modified']!=item['modified']:frappe.throw('源记录已变化，请重新选择当前版本。')
        refs.append(Q.ref_of(item))
    return refs,[file_evidence(a['name'],doc,a if a.get('digest') else None) for a in attachments]

def verify_feedback(doc,require_complete=False):
    v=Q.value(doc);feedback=v.get('feedback') or {}
    if v.get('approved_exclusion'):
        exclusion=S.read(v['approved_exclusion'],kind='QCExclusion')
        if exclusion.status!='Approved' or Q.value(exclusion)['hit_name']!=v['hit_name']:frappe.throw('误报复核依据无效。')
        return [],[]
    refs,files=evidence(doc,feedback.get('evidence') or [],feedback.get('attachments') or [])
    if require_complete:
        for ref in refs:
            current=Q.source(ref,doc.patient,doc.encounter_key)
            if not current.get('ready'):frappe.throw('关联临床任务尚未完成，不能关闭质控问题。')
    return refs,files

def preview(action,data):
    doc=S.read(data['name'],kind='QCIssue');access(doc)
    if action=='issue_evidence_options':
        v=Q.value(doc);files=[]
        for ref in v['hit_snapshot'].get('source_refs',[]):
            Q.source(ref,doc.patient,doc.encounter_key)
            for name in frappe.get_list('File',filters={'attached_to_doctype':ref['doctype'],'attached_to_name':ref['name'],'is_private':1},pluck='name',limit_page_length=101):
                files.append(file_evidence(name,doc))
        return dict(files=files)
    return detail(doc.name)

def command(action,data,request):
    doc=S.read(data['name'],True,kind='QCIssue');access(doc);version(doc,data.get('expected_modified'));v=Q.value(doc);c=caps(doc)
    if action=='issue_assign':
        if not c['can_assign']:S.deny()
        responsible=S.staff(data.get('responsible'),doc.patient,doc.encounter_key,doc.company)
        reviewer=S.staff(data.get('reviewer'),doc.patient,doc.encounter_key,doc.company,professional=True)
        if responsible==reviewer:frappe.throw('整改责任人与独立复核人必须分离。')
        due=get_datetime(data.get('due_at'))
        if due<=now_datetime():frappe.throw('请选择未来的整改截止时间。')
        note=checked(text,data.get('note'),'分派说明')
        v.setdefault('assignments',[]).append(dict(responsible=responsible,reviewer=reviewer,due_at=str(due),actor=frappe.session.user,at=str(now_datetime()),note=note))
        v.setdefault('original_due_at',v['hit_snapshot'].get('facts',{}).get('due_at'));v.setdefault('original_rectification_due_at',str(due));v['due_at']=str(due);doc.responsible=responsible;doc.reviewer=reviewer;doc.status='Assigned'
        Q.put(doc,v,'Issue Assigned',note);S.notify(doc,responsible,'质控问题待确认责任')
    elif action=='issue_accept':
        if not c['can_accept']:S.deny()
        checked(confirm,data.get('confirmed'));doc.status='In Progress';S.save(doc,'Issue Responsibility Accepted')
    elif action=='issue_feedback_save':
        if not c['can_feedback']:S.deny()
        entries=data.get('evidence') or [];attachments=data.get('attachments') or []
        refs,files=evidence(doc,entries,attachments) if entries else ([],[])
        completed=data.get('completed_at')
        if completed and get_datetime(completed)>now_datetime():frappe.throw('实际完成时间不能晚于当前时间。')
        v['feedback']=dict(cause=checked(text,data.get('cause'),'原因',False),measures=checked(text,data.get('measures'),'整改措施',False),completed_at=completed,evidence=refs,attachments=files,actor=frappe.session.user,saved_at=str(now_datetime()))
        doc.status='In Progress';Q.put(doc,v,'Feedback Draft Saved')
    elif action=='issue_feedback_submit':
        if not c['can_submit']:S.deny()
        checked(confirm,data.get('confirmed'));feedback=v.get('feedback') or {}
        for field,label in [('cause','问题原因'),('measures','整改措施'),('completed_at','实际完成时间')]:checked(text,feedback.get(field),label)
        verify_feedback(doc)
        v.setdefault('rounds',[]).append(dict(feedback=feedback,submitted_by=frappe.session.user,submitted_at=str(now_datetime())))
        doc.status='Pending Review';doc.submitted_at=now_datetime();Q.put(doc,v,'Feedback Submitted');S.notify(doc,doc.reviewer,'质控整改待独立复核')
    elif action=='issue_review':
        if not c['can_review']:S.deny()
        checked(confirm,data.get('confirmed'));checked(independent,'',doc.responsible,doc.reviewer,frappe.session.user,doc.status)
        note=checked(text,data.get('note'),'具体复核意见');decision=data.get('decision')
        if decision not in ('approve','return'):frappe.throw('复核决定无效。')
        if decision=='approve':verify_feedback(doc);doc.status='Approved'
        else:
            due=get_datetime(data.get('supplement_due_at'))
            if due<=now_datetime():frappe.throw('补充截止时间须晚于当前时间。')
            v['supplement_due_at']=str(due);doc.status='Returned'
        v.setdefault('decisions',[]).append(dict(decision=decision,note=note,actor=frappe.session.user,at=str(now_datetime()),feedback_digest=Q.digest(v.get('feedback'))))
        doc.reviewed_at=now_datetime();Q.put(doc,v,'Review '+decision,note)
        if decision=='return':S.notify(doc,doc.responsible,'整改复核退回补充')
    elif action=='issue_close':
        if not c['can_close']:S.deny()
        checked(confirm,data.get('confirmed'));note=checked(text,data.get('note'),'关闭说明');verify_feedback(doc,True)
        # Approved content remains frozen. Closure is a separate event and status.
        doc.status='Closed';S.save(doc,'Issue Closed',note)
    elif action=='issue_reopen':
        if not c['can_reopen']:S.deny()
        note=checked(text,data.get('note'),'重开原因');doc.status='In Progress';S.save(doc,'Issue Reopened',note)
    elif action=='issue_remind':
        if not c['can_remind'] or not c['overdue']:S.deny('仅对当前未关闭的逾期问题发送催办。')
        event=checked(text,data.get('event_id'),'催办事件编号',True,100);note=checked(text,data.get('note'),'催办说明')
        old=next((r for r in v.get('reminders',[]) if r['event_id']==event),None)
        if not old:
            for logged in S.history(doc):
                if logged['action']!='Issue Reminded':continue
                try:entry=Q.json.loads(logged.get('note') or '{}')
                except ValueError:continue
                if isinstance(entry,dict) and entry.get('event_id')==event:old=entry;break
        if old:return dict(S.public(doc),reminder=old),S.refs_for(doc),{}
        recipient=data.get('escalation_to')
        people=[doc.responsible]
        if recipient:people.append(S.staff(recipient,doc.patient,doc.encounter_key,doc.company))
        receipts=[dict(user=u,result=S.notify(doc,u,'质控问题逾期催办：'+doc.title)) for u in set(people) if u]
        # Notification evidence is append-only; an approved issue may remain frozen.
        receipt=dict(event_id=event,note=note,at=str(now_datetime()),receipts=receipts)
        if doc.status in ('Unassigned','Assigned','In Progress','Returned','Pending Review'):
            v.setdefault('reminders',[]).append(receipt);Q.put(doc,v,'Issue Reminded',event)
        else:S.log(doc,'Issue Reminded',Q.canonical(receipt))
        return dict(S.public(doc),reminder=receipt),S.refs_for(doc),{}
    else:frappe.throw('整改操作无效。')
    return S.public(doc),S.refs_for(doc),{}
