"""Read-only checks of every real quality source adapter on the dedicated QA site."""
import json
from pathlib import Path
import frappe,rehab
from frappe.utils import nowdate,add_days
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect()
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler
    frappe.set_user('Administrator')
    from rehab import document_v10_quality as Q,document_v10_store as S
    made=json.loads((O/'v10-quality-results.json').read_text())['created'];rule=S.read(made['rule']);checks=[]
    for kind in Q.RULE_SOURCES:
        definition=dict(S.value(rule),rule_type=kind,time_basis='recorded')
        data=dict(company=rule.company,patient=frappe.db.get_value('Rehab Assessment Task',made['task'],'patient'),starts_on=add_days(nowdate(),-365),ends_on=nowdate())
        result=Q.calculate(definition,data)
        assert result['denominator']==sum(r.get('included') and not r.get('unavailable') for r in result['rows'])
        assert result['rate'] is None if not result['denominator'] else 0<=result['rate']<=100
        for r in result['rows']:
            assert r.get('reason')
            if r.get('unavailable'):assert not r.get('hit') and not r.get('included')
        checks.append(dict(type=kind,rows=len(result['rows']),denominator=result['denominator'],gaps=len(result['gaps'])))
        print('PASS',kind,'rows',len(result['rows']),'gaps',len(result['gaps']),flush=True)
    (O/'v10-quality-sources-results.json').write_text(json.dumps(dict(checks=checks,failures=[])))
finally:frappe.db.rollback();frappe.destroy()
