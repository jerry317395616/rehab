"""Only the current financial recipient's source-authorized notices."""
from rehab.function_access import business_whitelist
import frappe
from rehab import billing_v11_store as S

@business_whitelist(methods=['POST'])
def my_notices():
    S.access();result=[]
    rows=frappe.get_all('Notification Log',filters={'for_user':frappe.session.user,'document_type':S.RECORD},fields=['name','subject','read','creation','document_type','document_name','email_content'],order_by='creation desc',limit_page_length=100)
    for row in rows:
        try:doc=S.read(row.document_name)
        except (frappe.PermissionError,frappe.DoesNotExistError):continue
        menu='03' if doc.kind.startswith(('Catalog','Mapping','Price')) else '04' if doc.kind.startswith(('Insurance','Exception')) else '01' if doc.kind in ('Fee','FeeCorrection','BillingBatch') else '02'
        result.append(dict(name=row.name,title=row.subject,read=row.read,creation=str(row.creation),link='/rehab/08/'+menu+'?record='+doc.name))
    return dict(rows=result,unread=sum(not r['read'] for r in result),notice='只显示当前本人且仍有权读取原业务的站内提醒；已读不代表业务复核完成。')

@business_whitelist(methods=['POST'])
def read_notice(name):
    S.access();doc=frappe.get_doc('Notification Log',name,for_update=True)
    if doc.for_user!=frappe.session.user or doc.document_type!=S.RECORD:S.deny('仅能读取本人的费用业务提醒。')
    source=S.read(doc.document_name)
    if not doc.read:
        frappe.db.set_value('Notification Log',doc.name,'read',1,update_modified=False)
        S.log(source,'Notification Read','本人阅读站内提醒；未代替业务复核。')
    return dict(name=doc.name,read=True)
