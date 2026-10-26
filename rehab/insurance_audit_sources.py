"""Audit authority belongs to the reader, never to the original clinician."""
import json
import frappe
from rehab.insurance_sources import deny,own_fields,policy_sources
from rehab.insurance_current import source_visible,read_doc
from rehab.insurance_history_sources import require_fields
from rehab.insurance_audit_rules import intents,verify_check

OWN={'Rehab Insurance Enforcement','Rehab Insurance Policy','Rehab Insurance Credential','Rehab Insurance Case','Rehab Funding Binding'}
NATIVE={'Company','Patient','User','Healthcare Practitioner','Insurance Payor','Therapy Type','Item','Code System','Code Value','Currency','UOM','Medical Department','Rehab Order','Rehab Treatment Task','Therapy Session','Sales Invoice','Sales Invoice Item','Inpatient Record','Patient Appointment','Patient Encounter','Rehab Clinical Record','Rehab Nursing Task','Rehab Clinical Template','Rehab Acupoint'}


class Authority:
    def __init__(self,company,patient):self.company=company;self.patient=patient;self.checked=set()
    def native(self,dt,name,fields):
        fields=set(fields)-{'doctype'};key=(dt,name,tuple(sorted(fields)))
        if key in self.checked:return
        if dt not in NATIVE or not name:deny('审计来源类型或原始身份不受支持。')
        require_fields(dt,fields,frappe.session.user)
        d=read_doc(dt,name)
        if dt=='Sales Invoice Item':
            if d.parenttype!='Sales Invoice' or d.parentfield!='items':deny()
            self.native('Sales Invoice',d.parent,{'name','patient','company'})
        elif not source_visible(dt,name):deny('缺少已冻结来源的当前原始记录权限。')
        self.checked.add(key)
        return d
    def own(self,dt,name,fields):
        if dt not in OWN or not own_fields(dt,set(fields)):deny()
        d=read_doc(dt,name)
        if d.company!=self.company or d.get('patient') and d.patient!=self.patient:deny('审计版本与原患者或机构不一致。')
        self.native('Company',d.company,{'name'})
        if d.get('patient'):self.native('Patient',d.patient,{'name'})
        return d
    def groups(self,groups):
        for dt,rows in groups.items():
            if dt=='excluded_therapy_predicate':continue
            if dt not in NATIVE or not isinstance(rows,list):deny('冻结原始依据结构不受支持。')
            for row in rows:
                self.native(dt,row['name'],set(row))
                if dt=='Sales Invoice Item':
                    d=read_doc(dt,row['name'])
                    if d.parent!=row.get('parent') or row.get('parenttype')!='Sales Invoice' or row.get('parentfield')!='items':deny('已冻结收费明细的原父单据已变化。')
    def intent(self,item):
        dt=item['doctype'];data=item['data'];fields=set(data)-{'items','doctype'}
        if dt not in NATIVE or data.get('company')!=self.company or data.get('patient')!=self.patient:deny()
        require_fields(dt,fields|({'items'} if 'items' in data else set()),frappe.session.user)
        if item.get('native_name'):
            d=self.native(dt,item['native_name'],fields)
            if d is None:d=read_doc(dt,item['native_name'])
            if (d.company,d.patient)!=(self.company,self.patient):deny('原业务的当前患者或机构已改变。')
        for row in data.get('items',[]):require_fields('Sales Invoice Item',set(row),frappe.session.user)
    def qualify(self,row):
        person=row.get('person');account=row.get('account')
        if person:self.native('Healthcare Practitioner',person['name'],set(person))
        for link in row.get('unique_links',[]):self.native('Healthcare Practitioner',link,{'name'})
        if account:
            self.native('User',account['name'] if isinstance(account,dict) else account,set(account) if isinstance(account,dict) else {'name'})
        for entry in row.get('credentials',[]):
            r=entry['record'];self.own('Rehab Insurance Credential',r['name'],set(r))
            self.groups(json.loads(r['source_json']));self.groups(entry['current'])
    def check(self,d,value):
        verify_check(d,value)
        self.native('Company',self.company,{'name'});self.native('Patient',self.patient,{'name','customer'})
        self.native('User',value['actor'],{'name'})
        for item in intents(value):self.intent(item)
        self.groups((value.get('evidence') or {}).get('records',{}))
        self.own('Rehab Insurance Enforcement',value['control']['name'],{'name','company','content_digest','source_digest'})
        for policy in value['policies']:self.own('Rehab Insurance Policy',policy['name'],{'name','company','content_json','source_json','content_digest','source_digest'})
        if value.get('policy_content'):
            if value['policy_content']['company']!=self.company:deny()
            policy_sources(value['policy_content'])
        for route in value['routes']:
            r=route['route'];self.native('Rehab Order',route['order'],{'name','patient','company'})
            self.own('Rehab Insurance Case',r['insurance_case'],{'name','company','patient','mode'})
            self.own('Rehab Funding Binding',r['binding'],{'name','company','patient','mode'})
            ep=r['episode'];self.native(ep['episode_type'],ep['episode'],{'name','patient','company'})
        for row in value['qualifications']:self.qualify(row)
        deps=value.get('clinical_dependencies') or {}
        if deps:
            t=deps['template'];self.native('Rehab Clinical Template',t['name'],set(t))
            for name,point in deps.get('points',{}).items():self.native('Rehab Acupoint',name,set(point)|{'name'})
        return self
