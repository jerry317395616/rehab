"""V15 message projections, read markers and explicit receipt-based recovery."""
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import workbench_v15_store as S, workbench_v15_tasks as T
from rehab.alert_rules import SOURCES

SOURCE_KIND = {T.ASSESSMENT:'assessment', T.TREATMENT:'treatment', T.NURSING:'nursing',T.REVIEW:'review'}


def event(event_name, recipient, kind, source, company, department, label, actor=None, transfer=None):
    name = S.key('recipient', event_name, recipient)
    row = S.find(name,'message')
    if row:
        return row
    row = S.save('message',name,principal=recipient,company=company,department=department,source=source,
                 state='Delivered',data=dict(event=event_name,kind=kind,label=label,actor=actor,transfer=transfer))
    S.save('attempt',S.key(name,'internal','first'), principal=recipient, company=company, department=department,
           source=name, state='Delivered', data=dict(channel='院内消息', actor=actor))
    frappe.publish_realtime('rehab_workbench_update', {'refresh': True}, user=recipient, after_commit=True)
    return row


def nudge(task):
    kind = SOURCE_KIND[task.doctype]
    recent = S.rows('message', {'source':task.name,'principal':task.assigned_to,
                              'creation':['>=', now_datetime()-timedelta(minutes=5)]},limit=100)
    for row in recent:
        data = S.body(row)
        if data.get('label') == '任务催办' and data.get('kind') == kind:
            return dict(name=row.name, merged=True)
    key = S.key('nudge',task.doctype,task.name,task.assigned_to,str(now_datetime()))
    row = event(key,task.assigned_to,kind,task.name,task.company,task.department,'任务催办',frappe.session.user)
    return dict(name=row.name, merged=False)


def read_marker(identifier):
    row = S.find(S.key('reading',frappe.session.user,identifier),'read')
    return str(row.creation) if row else None


def alert_source(row, user):
    from rehab.alert_sources import visible
    if row.kind not in SOURCES or row.source_doctype != SOURCES[row.kind][0] or not visible(row.kind,row.source_name,user,row):
        S.deny()
    return frappe.get_doc(row.source_doctype,row.source_name)


def attempt_rows(name):
    return [S.public_attempt(row) for row in reversed(S.rows('attempt',{'source':name},limit=100))]


def message(identifier, sender=False, compact=False):
    S.text(identifier,'消息编号',200)
    user = frappe.session.user
    if identifier.startswith('alert:'):
        name = identifier[6:]
        if not frappe.db.exists('Rehab Alert',name):
            S.deny()
        row = frappe.get_doc('Rehab Alert',name)
        if row.recipient != user:
            S.deny()
        src = alert_source(row,user)
        department = src.get('department') or src.get('clinical_department') or src.get('medical_department')
        if not S.in_scope(user,'Company',row.company) or (department and not S.scope(row.company,department)):
            S.deny()
        kind = SOURCE_KIND.get(row.source_doctype)
        task = S.checked(T.serialize,T.source(kind,src.name),compact=compact) if kind else None
        state = src.get('status') if S.fields_allowed(row.source_doctype,{'status'}) else None
        target = None
        if row.kind=='PreDischarge' and S.fields_allowed(row.source_doctype,{'patient','company'}) and (
            S.in_scope(user,'Patient',src.patient)):
            target = dict(path='/02/02',patient=src.patient,encounter='ip:'+src.name)
        elif not task and S._visible_link(row.source_doctype,src.name):
            from urllib.parse import quote
            target = dict(path='/desk/'+row.source_doctype.lower().replace(' ','-')+'/'+quote(src.name,safe=''))
        result = dict(name=identifier,event=row.name,at=str(row.creation),subject=SOURCES[row.kind][3],company=row.company,department=department,can_mark_read=True,
                      type='业务提醒', recipient=T.username(user), task=task, source=src.name,
                      read_at=read_marker(identifier), delivery='Delivered',status=task['status'] if task else state,
                      patient=task['patient'] if task else (target or {}).get('patient'),
                      patient_name=task['patient_name'] if task else None, target=target)
        result['attempts'] = [dict(name=row.name,status='Delivered',channel='院内消息',at=str(row.creation))]
        for attempt in [] if compact else frappe.get_all('Rehab Alert Delivery', filters={'alert':row.name,'recipient':user},
                                      pluck='name',limit_page_length=60):
            value = S.checked(external,attempt,False)
            if value:
                result['attempts'].append(value)
        if not compact:result['attempts'] += attempt_rows(identifier)
        return result
    if identifier.startswith('handoff:'):
        name = identifier[8:]
        if not frappe.db.exists('Rehab Handoff Notice',name):
            S.deny()
        notice = frappe.get_doc('Rehab Handoff Notice',name)
        if notice.recipient != user:
            S.deny()
        from rehab.transfer_api import read, decision
        req, _, src = read(notice.transfer_request)
        if not S.scope(src.company,src.department,applicable=T.TREATMENT):
            S.deny()
        current = decision(req)
        row = dict(name=identifier,event=req.name,at=str(notice.creation),subject='治疗交接通知',company=src.company,department=src.department,can_mark_read=True,
                   type='交接通知',recipient=T.username(user),task=T.serialize(src,compact=compact),source=src.name,
                   transfer=req.name, read_at=read_marker(identifier),delivery='Delivered',
                   status=current.decision if current else 'Pending',patient=src.patient,patient_name=src.patient_name)
        row['attempts'] = [dict(name=notice.name,status='Delivered',channel='院内消息',at=str(notice.creation))]
        return row
    row = S.find(identifier,'message')
    data = S.body(row) if row else {}
    if not row or (row.principal != user and (not sender or data.get('actor') != user)):
        S.deny()
    if not S.scope(row.company,row.department):
        S.deny()
    if data.get('transfer'):
        transfer = T.transfer_view(data['transfer'],compact=compact)
        task, status = transfer['task'], transfer['task']['status']
    else:
        task = T.serialize(T.source(data['kind'],row.source),compact=compact)
        status = task['status']
    marker = S.find(S.key('reading',row.principal,row.name),'read')
    return dict(name=row.name,event=data['event'],at=str(row.creation),type=data['label'],company=row.company,department=row.department,can_mark_read=row.principal==user,
                subject=task['label']+' · '+data['label'],recipient=T.username(row.principal),
                task=task,source=row.source,assessment_transfer=data.get('transfer'),
                patient=task['patient'],patient_name=task['patient_name'],read_at=str(marker.creation) if marker else None,
                status=status,delivery=row.state,**({} if compact else dict(attempts=attempt_rows(row.name))))


def inbox(day=None,compact=False):
    user = frappe.session.user
    cutoff = now_datetime()-timedelta(days=30)
    common = {'recipient':user,'creation':['>=',cutoff]}
    if day:
        start = S.day(day)
        common['creation'] = ['between',[str(start)+' 00:00:00',str(start)+' 23:59:59.999999']]
    native = S.rows('message',{'principal':user,'creation':common['creation']},limit=301)
    if len(native)>300:frappe.throw('当前消息来源超过300条，请按单日查询。')
    names = [r.name for r in native]
    for dt,prefix in (('Rehab Alert','alert:'),('Rehab Handoff Notice','handoff:')):
        found=frappe.get_all(dt,filters=common,pluck='name',order_by='creation desc,name desc',limit_page_length=301)
        if len(found)>300:frappe.throw('当前消息来源超过300条，请按单日查询。')
        names.extend(prefix+n for n in found)
    if len(names)>900:
        frappe.throw('消息较多，请按单日查询。')
    return sorted(filter(None,(S.checked(message,n,compact=compact) for n in names)),key=lambda r:(r['at'],r['name']),reverse=True)


def read_many(ids):
    user = frappe.session.user
    result = []
    for identifier in ids:
        row = S.checked(message,identifier,compact=True)
        if not row:
            result.append(dict(name=identifier,status='Skipped', reason='当前无权读取此消息'))
        elif row['read_at']:
            result.append(dict(name=identifier,status='Skipped',reason='消息已经标记已读'))
        else:
            S.save('read',S.key('reading',user,identifier),principal=user,source=identifier,
                   state='Read',data=dict(event=row['event']))
            result.append(dict(name=identifier,status='Read', reason='阅读时间已保存'))
    return dict(items=result)


def external(name, operator=True, lock=False):
    if operator and not S.authorized(S.OPS):
        S.deny()
    row = frappe.get_doc('Rehab Alert Delivery',name,for_update=lock)
    if not operator and row.recipient != frappe.session.user:
        S.deny()
    alert = frappe.get_doc('Rehab Alert',row.alert)
    if (row.recipient,row.company)!=(alert.recipient,alert.company):
        S.deny()
    if operator:
        if alert.kind not in SOURCES or SOURCES[alert.kind][0] != alert.source_doctype:
            S.deny()
        src = frappe.get_doc(alert.source_doctype,alert.source_name)
    else:
        src = alert_source(alert,row.recipient)
    department = src.get('department') or src.get('clinical_department') or src.get('medical_department')
    if not S.scope(row.company,department,applicable='Rehab Alert Delivery'):
        S.deny()
    receipt = {}
    if row.channel == 'WeChat Service Account' and row.status=='Accepted' and frappe.db.table_exists('Rehab Alert Provider Receipt'):
        from rehab import wechat_receipts as W, wechat_receipt_rules as R
        if W._linked(row):
            reports = W._rows(row)
            try:
                W._verify_rows(reports,row)
                receipt = R.summarize(reports[:200],len(reports)>200)
            except (ValueError,KeyError):
                receipt = {'status':'Conflict'}
    status = row.status
    if receipt.get('status') == 'Delivered':
        status = 'Delivered'
    elif receipt.get('status') in ('Rejected','Failed'):
        status = 'Failed'
    elif receipt.get('status') in ('Conflict','Unknown'):
        status = 'Unknown'
    binding = frappe.get_doc('Rehab Alert Delivery Binding',row.binding)
    from rehab.alert_delivery_api import binding_current
    binding_ok = (binding.recipient,binding.company,binding.channel)==(row.recipient,row.company,row.channel) and binding_current(binding)
    recipient_ok = bool(binding_ok and S.checked(alert_source,alert,row.recipient) and
                        S.scope(row.company,department,row.recipient,'Rehab Alert Delivery'))
    return dict(name=row.name,event=alert.name,source=alert.source_name,company=row.company,department=department,
                status='Provider Accepted' if status=='Accepted' else status,
                channel=row.channel, at=str(row.created_at), changed_at=str(row.changed_at), version=str(row.modified),
                recipient=T.username(row.recipient) if operator else None,
                can_retry=bool(status=='Failed' and recipient_ok),
                receipt_status=receipt.get('status'), retry=attempt_rows('alert:'+alert.name),
                binding_ok=binding_ok)


def failures(company, department):
    if not S.authorized(S.OPS) or not S.scope(company,department,applicable='Rehab Alert Delivery'):
        S.deny()
    names = frappe.get_all('Rehab Alert Delivery',filters={'company':company,'status':['in',['Failed','Unknown','Accepted','Suppressed']]},
                          fields=['name','alert'],order_by='changed_at desc,name',limit_page_length=501)
    if len(names)>500:
        frappe.throw('异常范围超过在线限制，请由消息运维核对待处理队列。')
    results = []
    for row in names:
        alert = frappe.get_doc('Rehab Alert',row.alert)
        if alert.kind not in SOURCES or alert.source_doctype != SOURCES[alert.kind][0] or not frappe.db.exists(alert.source_doctype,alert.source_name):
            continue
        scope_department = next((key for key in ('department','clinical_department','medical_department')
                                 if frappe.get_meta(alert.source_doctype).has_field(key)),None)
        if not scope_department or frappe.db.get_value(alert.source_doctype,alert.source_name,scope_department)!=department:
            continue
        item = S.checked(external,row.name)
        if item and item['status'] != 'Delivered':
            results.append(item)
    return results


def retry(name, expected, reason):
    row = external(name,lock=True)
    S.exact_version(row['version'],expected)
    original = frappe.get_doc('Rehab Alert Delivery',name)
    key = S.key('recovery',row['event'],original.recipient,'internal')
    earlier = S.find(key,'attempt',True)
    if earlier:
        return S.public_attempt(earlier)
    if not row['can_retry']:
        frappe.throw('必须取得明确失败回执且接收授权和渠道绑定仍有效，才能补发。')
    # The original alert is already the recipient's durable in-app inbox row.
    # The explicit fallback records a second channel attempt, using the same event.
    src = frappe.get_doc('Rehab Alert',original.alert)
    native = alert_source(src,original.recipient)
    department = native.get('department') or native.get('clinical_department') or native.get('medical_department')
    new = S.save('attempt',key,principal=original.recipient,company=original.company,department=department,
                 source='alert:'+src.name,state='Delivered',data=dict(channel='院内消息',reason=reason,
                 original=name,actor=frappe.session.user,event=src.name))
    frappe.publish_realtime('rehab_workbench_update',{'refresh':True},user=original.recipient,after_commit=True)
    return S.public_attempt(new)
