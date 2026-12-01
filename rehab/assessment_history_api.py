from rehab.function_access import business_whitelist
import frappe
from rehab import assessment_api as A
from rehab.assessment_history_sources import history,read
from rehab.assessment_history_rules import episode_filters
from rehab.protocol_api import checked

@business_whitelist(methods=['POST'])
def get_history(name,scope='episode',detail='summary',version='current'):return history(name,scope,detail,version)

@business_whitelist(methods=['POST'])
def get_record(anchor,name,scope='episode'):
    source,_,_,_=read(anchor,complete=False);doc,value,_,_=read(name)
    if (source.patient,source.company,source.assessment_template)!=(doc.patient,doc.company,doc.assessment_template):A._deny('所选记录不属于当前患者、机构及评估量表。')
    expected=checked(episode_filters,source,scope)
    for key,want in expected.items():
        if isinstance(want,list):
            if doc.get(key):A._deny()
        elif doc.get(key)!=want:A._deny('所选历史记录不属于本次比较范围。')
    return dict(record=value)
