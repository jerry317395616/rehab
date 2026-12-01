"""Only the authenticated patient and their currently live hospital grant."""
from rehab.function_access import business_whitelist
import frappe
from rehab import assistant_api as api
from rehab.patient_portal_api import own

@business_whitelist(methods=['POST'])
def get_options(name,mode='Education'):
    g,_=own(name);return api.get_options(g.company,mode,g.name)

@business_whitelist(methods=['POST'])
def search(name,question,mode='Education'):
    g,_=own(name);return api.search(g.company,question,mode,g.name)

@business_whitelist(methods=['POST'])
def create_session(name,mode,request_id):
    g,_=own(name);return api.create_session(g.company,mode,request_id,g.name)

@business_whitelist(methods=['POST'])
def get_sessions(name,page_number=1):
    g,_=own(name);return api.get_sessions(g.company,page_number,g.name)

def require_session(name):
    from rehab.assistant_sources import session,deny
    d,g=session(name)
    if not g:deny()

@business_whitelist(methods=['POST'])
def get_session(name,page_number=1):require_session(name);return api.get_session(name,page_number)

@business_whitelist(methods=['POST'])
def ask(name,question,request_id,confirmed=False):require_session(name);return api.ask(name,question,request_id,confirmed)

@business_whitelist(methods=['POST'])
def cancel(name,turn_name):require_session(name);return api.cancel(name,turn_name)

@business_whitelist(methods=['POST'])
def archive(name):require_session(name);return api.archive(name)

@business_whitelist(methods=['POST'])
def feedback(name,turn_name,value,note=''):require_session(name);return api.feedback(name,turn_name,value,note)
