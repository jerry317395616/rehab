"""Generate the private append-only operational assignment history."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / 'rehab/rehab/doctype/rehab_assignment_rule'
root.mkdir(exist_ok=True)
(root / '__init__.py').touch()
spec = [
    ('rehab_order', '康复医嘱', 'Link', 'Rehab Order'),
    ('revision', '版本', 'Int', None), ('action', '变更', 'Select', 'Set\nClear'),
    ('effective_from', '适用任务开始时间', 'Datetime', None),
    ('assigned_to', '默认治疗师', 'Link', 'User'), ('team_mode', '治疗组规则', 'Select', 'Keep\nFixed'),
    ('therapy_team', '默认治疗组', 'Link', 'Rehab Therapy Team'),
    ('source_task', '发起治疗任务', 'Link', 'Rehab Treatment Task'),
    ('actor', '操作人', 'Link', 'User'), ('event_time', '操作时间', 'Datetime', None),
    # Plain audit text: retain authored characters; all UI renders it with textContent.
    ('reason', '原因', 'Code', 'Text'), ('previous_rule', '前一版本', 'Link', 'Rehab Assignment Rule'),
    ('content_digest', '内容摘要', 'Data', None)]
fields = [dict(fieldname=n, label=l, fieldtype=t, read_only=1,
    **({'options':o} if o else {}), **({'search_index':1} if n in ('rehab_order', 'effective_from') else {}),
    **({'reqd':1} if n in ('rehab_order','revision','action','effective_from','team_mode','actor','event_time','reason','content_digest') else {})) for n,l,t,o in spec]
value = dict(doctype='DocType', name='Rehab Assignment Rule', module='Rehab', custom=0,
    engine='InnoDB', autoname='hash', allow_rename=0, track_changes=1,
    field_order=[f['fieldname'] for f in fields], fields=fields, permissions=[])
(root / 'rehab_assignment_rule.json').write_text(json.dumps(value,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
(root / 'rehab_assignment_rule.py').write_text('from rehab.assignment_api import AssignmentRule\n\nclass RehabAssignmentRule(AssignmentRule):\n    pass\n',encoding='utf-8')
