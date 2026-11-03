"""Post-commit targeted screening; scheduled scanning remains the recovery path."""
import json
import frappe
from frappe.utils import today
from rehab.assessment_rules import digest
from rehab.screening_fast_rules import FIELDS, admissions, fingerprint

RULE_BATCH = 20


def _diagnostic(error):
    try:frappe.logger('rehab_screening',allow_site=True).warning('快速筛查处理失败：%s',type(error).__name__)
    except Exception:pass


def changed(doc, method=None):
    try:_track_change(doc)
    except Exception as error:_diagnostic(error)


def _track_change(doc):
    if doc.doctype not in FIELDS or not doc.name:
        return
    before=fingerprint(doc.doctype,doc.get_doc_before_save())
    if before==fingerprint(doc.doctype,doc):
        return
    doctype,name=doc.doctype,doc.name
    pending=getattr(frappe.local,'_rehab_fast_screening',None)
    if pending is None:pending=frappe.local._rehab_fast_screening={}
    key=(doctype,name)
    if key in pending:return
    pending[key]=before

    def after_commit():
        try:
            if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:return
            current=frappe.get_doc(doctype,name) if frappe.db.exists(doctype,name) else None
            for admission in admissions(doctype,pending.get(key),fingerprint(doctype,current)):
                enqueue_if_needed(admission)
        except Exception as error:
            # The bounded scheduled scan is the recovery path; never break the source commit.
            _diagnostic(error)
        finally:pending.pop(key,None)

    frappe.db.after_commit.add(after_commit)
    frappe.db.after_rollback.add(lambda:pending.pop(key,None))


def enqueue_if_needed(admission):
    source=frappe.db.get_value('Inpatient Record',admission,['company','status','docstatus'],as_dict=True)
    if not source or source.docstatus==2 or source.status not in ('Admitted','Discharge Scheduled') or not source.company:
        return
    rules=frappe.db.sql("""select 1 from `tabRehab Screening Rule` sr
        inner join tabUser su on su.name=sr.recipient and su.enabled=1 and su.user_type='System User'
        where sr.company=%s and sr.status='Published' and JSON_EXTRACT(sr.content_json,'$.automatic')=true
          and JSON_UNQUOTE(JSON_EXTRACT(sr.content_json,'$.review_due_on'))>=%s limit 1""",(source.company,today()))
    if rules:enqueue(admission,'')


def enqueue(admission,cursor):
    return frappe.enqueue('rehab.screening_fast.scan_admission',queue='short',timeout=120,
        job_id='rehab-screening-fast-'+digest([admission,cursor]),deduplicate=True,admission=admission,cursor=cursor)


def scan_admission(admission,cursor=''):
    """Evaluate a bounded rule page as each rule's current authorized recipient."""
    if not isinstance(admission,str) or not admission or len(admission)>140 or not isinstance(cursor,str) or len(cursor)>140:
        return
    if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:return
    source=frappe.db.get_value('Inpatient Record',admission,['company','status','docstatus'],as_dict=True)
    if not source or source.docstatus==2 or source.status not in ('Admitted','Discharge Scheduled') or not source.company:return
    from rehab import screening_api as api
    rows=frappe.db.sql(f"""select sr.name,sr.recipient from `tab{api.RULE}` sr
        inner join tabUser su on su.name=sr.recipient and su.enabled=1 and su.user_type='System User'
        where sr.company=%s and sr.status='Published' and sr.name>%s
          and JSON_EXTRACT(sr.content_json,'$.automatic')=true
          and JSON_UNQUOTE(JSON_EXTRACT(sr.content_json,'$.review_due_on'))>=%s
        order by sr.name limit %s""",(source.company,cursor,today(),RULE_BATCH+1),as_dict=True)
    original=frappe.session.user
    for row in rows[:RULE_BATCH]:
        try:
            frappe.set_user(row.recipient)
            rule=api.read(api.RULE,row.name,True);content=json.loads(rule.content_json)
            if rule.company!=source.company or not api.active(rule) or not content['automatic'] or content.get('care_setting','Inpatient')!='Inpatient':
                frappe.db.rollback();continue
            current=api.inspect(admission,rule)
            if current['source']['current'] and current['match']['state']=='Matched':
                api.screen_admission(admission,rule.name)
            frappe.db.commit()
        except Exception as error:
            frappe.db.rollback()
            _diagnostic(error)
        finally:
            frappe.set_user(original)
    if len(rows)>RULE_BATCH:
        try:enqueue(admission,rows[RULE_BATCH-1].name)
        except Exception as error:_diagnostic(error)
