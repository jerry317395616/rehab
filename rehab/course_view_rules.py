"""Presentation states follow recorded milestones, without clinical interpretation."""
from decimal import Decimal, InvalidOperation


def node_state(course_status, completed, node, evaluations, complete_scope=True):
    if not complete_scope or completed is None:
        return dict(state='unknown', ready=False, reason='进度或评估来源不完整，须核对读取范围。')
    active=[r for r in evaluations if r['status'] in ('Draft','Submitted')]
    if len(active)>1 or any(r['docstatus']!=(1 if r['status']=='Submitted' else 0) for r in active):
        return dict(state='unknown', ready=False, reason='节点有效记录或归档状态不一致，须核对。')
    if active and active[0]['status']=='Submitted':
        return dict(state='archived', ready=False, reason='节点评估已在系统内归档，内容冻结。')
    if course_status!='Active':
        return dict(state='draft' if active else 'inactive', ready=False, reason='疗程尚未启用。' if course_status=='Draft' else '疗程已结束，节点仅供查阅。')
    expected=node['session_number'] if node['stage']=='Final' else node['session_number']-1
    if completed<expected:
        return dict(state='waiting', ready=False, reason=f'还需完成并闭合 {expected-completed} 次治疗，才到达本节点。')
    if completed>expected:
        return dict(state='missed', ready=False, reason='治疗进度已越过本节点，须核对原始记录，不能补造节点。')
    return dict(state='draft' if active else 'pending', ready=True, reason='已到达本节点，须由指定人员评估并确认。')


def close_blockers(course, progress, nodes, complete_scope=True):
    if not complete_scope or progress.get('completed') is None:return ['疗程进度或节点来源范围不完整。']
    reasons=[]
    if course.get('current_task'):reasons.append('仍有尚未闭合的实际执行位置。')
    if any(n.get('has_draft') for n in nodes):reasons.append('仍有节点评估草稿，须先归档或按原因取消。')
    termination=list(reasons)
    if progress['completed']!=course.get('session_count'):reasons.append('计划治疗次数尚未全部闭合。')
    if any(n['state']!='archived' for n in nodes):reasons.append('仍有必需节点未归档。')
    return dict(complete=reasons,terminate=termination)


def nrs_delta(current, previous):
    if not current or not previous or current.get('method')!='NRS' or previous.get('method')!='NRS':return None
    location=(current.get('location') or '').strip()
    if not location or location!=(previous.get('location') or '').strip():return None
    try:
        if current.get('score') is None or previous.get('score') is None:return None
        a,b=Decimal(str(current['score'])),Decimal(str(previous['score']))
        if not a.is_finite() or not b.is_finite() or not 0<=a<=10 or not 0<=b<=10 or a%1 or b%1:return None
        return int(a-b)
    except (InvalidOperation,ValueError,TypeError):return None
