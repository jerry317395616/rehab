"""Remove only unregistered export files reserved by a sealed saved design."""
import hashlib,hmac
import frappe
from rehab.brand_rules import DESIGN,output_slots
from rehab.brand_models import validate_record

def keys(d):
    value,_,_=validate_record(d)
    for index,(_,kind) in enumerate(output_slots(value)):
        opaque=hmac.new(bytes.fromhex(d.storage_seed),('rehab-brand-output-v1:'+d.name+':'+str(index)).encode(),hashlib.sha256).hexdigest()[:32]
        yield opaque+'.'+kind.lower()

def discard_unregistered(d):
    from rehab.discipline_media import storage_path
    from pathlib import Path
    if d.status!='Saved':return 0
    parent=Path(frappe.get_site_path('private','files','rehab-discipline')).resolve();removed=0
    for key in keys(d):
        # Native registration is authoritative even during reconciliation.
        if frappe.db.sql('select name from `tabRehab Discipline Asset` where storage_key=%s limit 1 lock in share mode',(key,)):continue
        path=storage_path(key)
        if path.is_symlink() or path.resolve().parent!=parent:frappe.throw('设计导出存储路径不一致，须先核对。')
        if path.is_file():path.unlink();removed+=1
    return removed

def tick():
    if frappe.session.user!='Administrator':frappe.throw('仅系统后台可清理未登记的设计导出。',frappe.PermissionError)
    if not frappe.db.table_exists(DESIGN):return dict(checked=0,recovered=0)
    from frappe.exceptions import QueryDeadlockError,QueryTimeoutError
    cursor=frappe.cache.get_value('rehab-brand-cleanup-cursor') or ''
    rows=frappe.db.sql("select name from `tabRehab Brand Design` where status='Saved' and name>%s order by name limit 50",(cursor,));recovered=0;checked=0
    if not rows:frappe.cache.delete_value('rehab-brand-cleanup-cursor');return dict(checked=0,recovered=0)
    for row in rows:
        frappe.db.rollback()
        try:
            # The active publisher keeps this same lock until commit. No age
            # guess or modified clock is used to decide whether it has ended.
            frappe.db.sql('select name from `tabRehab Brand Design` where name=%s for update nowait',(row[0],))
            d=frappe.get_doc(DESIGN,row[0],for_update=True);validate_record(d);checked+=1
            removed=discard_unregistered(d)
            if removed:
                from rehab.brand_api import event
                event(d,'Recovered');recovered+=removed
            frappe.db.commit()
        except (QueryDeadlockError,QueryTimeoutError):frappe.db.rollback()
        finally:frappe.cache.set_value('rehab-brand-cleanup-cursor',row[0])
    return dict(checked=checked,recovered=recovered)
