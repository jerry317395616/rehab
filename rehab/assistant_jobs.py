"""One committed dispatch per request; validate sources again before disclosure."""
import json,uuid
import frappe
from frappe.utils import now_datetime
from rehab.assistant_rules import TURN,model_messages,reply
from rehab.assistant_sources import session,context,access_fields,deny
from rehab.assistant_api import permission_fields
from rehab.assistant_policy_api import save,event
from rehab.assistant_provider import complete,ProviderUnavailable
from rehab.patient_portal_rules import canonical,digest


def finish(name,status,error_code=None,answer=None,run_key=None):
    t=frappe.get_doc(TURN,name,for_update=True)
    if t.status not in ('Queued','Running') or run_key is not None and t.run_key!=run_key:return False
    t.status=status;t.completed_at=now_datetime();t.error_code=error_code
    if answer is not None:t.answer_json=canonical(answer);t.answer_digest=digest(answer)
    save(t);event(t,status,'后台任务记录本次实际处理结果；不代表临床审核或医疗授权。');frappe.db.commit();return True


def execute(turn_name):
    """Not whitelisted. RQ runs under the original enabled actor's live scopes.

    Running is committed before network I/O. A killed/uncertain dispatch is never
    silently repeated. Cancellation prevents accepting a later provider reply.
    """
    from rehab.assistant_api import lock_actor
    original=frappe.session.user;actor=frappe.db.get_value(TURN,turn_name,'created_by')
    if not actor:return
    run_key=None
    try:
        frappe.set_user(actor);t=frappe.get_doc(TURN,turn_name,for_update=True)
        if t.status!='Queued':frappe.db.rollback();return
        lock_actor();d,g=session(t.session);permission_fields(TURN,g)
        if d.status!='Open':finish(t.name,'Cancelled','SessionArchived');return
        agreed=json.loads(t.consent_json)
        if not t.data_consent or digest(agreed)!=t.consent_digest or agreed['question_digest']!=digest(t.question):frappe.throw('模型处理同意摘要不一致。')
        source=context(d,t.question,t.sequence)
        if any(agreed[k]!=source[k] for k in ('policy','policy_content_digest','policy_source_digest','processing_location','mode','history_digest')):finish(t.name,'Stale','ConsentScopeChanged');return
        if not source['passages']:finish(t.name,'Declined','NoCurrentKnowledge');return
        t.source_json=canonical(source);t.source_digest=digest(source);t.run_key=run_key=uuid.uuid4().hex;t.started_at=now_datetime();t.status='Running';save(t);event(t,'Dispatched','后台任务按本次同意的模型位置及当前知识和本人授权启动；不开放业务写入工具。');frappe.db.commit()
        raw=complete(model_messages(t.question,source['passages'],d.mode,history=source['history']),source['processing_location'],source['provider_digest'],t.name)
        result=reply(raw,source['passages'])
        # A new native transaction and refreshed role/field caches prevent a
        # model latency interval from preserving withdrawn source authority.
        frappe.db.rollback();frappe.clear_cache();frappe.local.document_cache={}
        current=frappe.get_doc(TURN,t.name,for_update=True)
        if current.status!='Running' or current.run_key!=run_key:frappe.db.rollback();return
        d,g=session(t.session);permission_fields(TURN,g)
        try:latest=context(d,t.question,t.sequence)
        except frappe.PermissionError:raise
        except (frappe.ValidationError,ProviderUnavailable):finish(t.name,'Stale','SourceChanged',run_key=run_key);return
        if d.status!='Open' or digest(latest)!=t.source_digest:finish(t.name,'Stale','SourceChanged',run_key=run_key);return
        finish(t.name,'Declined' if result['insufficient'] else 'Ready',answer=result,run_key=run_key)
    except ProviderUnavailable as e:
        frappe.db.rollback();finish(turn_name,'Failed',str(e) if str(e) in ('NotInstalled','NotConfigured','ConfigurationChanged','ResponseTooLarge','UnexpectedTools','InvalidResponse','TransportOrResponseFailure') else 'ProviderUnavailable',run_key=run_key)
    except frappe.PermissionError:
        frappe.db.rollback();finish(turn_name,'Stale' if run_key else 'Failed','CurrentPermissionChanged',run_key=run_key)
    except Exception:
        # Raw provider exceptions, prompt text, credentials and endpoint bodies
        # never enter browser responses or native error logs via this adapter.
        frappe.db.rollback();finish(turn_name,'Failed','SourceOrReplyValidationFailed',run_key=run_key)
    finally:frappe.set_user(original)
